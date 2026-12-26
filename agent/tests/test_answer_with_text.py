"""Nessun turno finisce senza una risposta da leggere: se il modello non scrive, gliela chiediamo una volta."""

import asyncio
import functools
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.agents import answer
from app.agents.answer import ASK_FOR_TEXT, FALLBACK, AnswerWithText, with_text

BUTTONS = {"name": "suggest_follow_up_suggestions", "args": {"suggestions": []}, "id": "call-buttons"}
FIELD = {"name": "set_field", "args": {"field_id": "corso", "value": "LM Scienze Storiche"}, "id": "call-field"}
TURN = [AIMessage("Quale corso frequenti?"), HumanMessage("scienze storiche")]


def sync(test):
    """I test sono funzioni async: le eseguiamo con asyncio.run, come gli altri test del progetto."""
    @functools.wraps(test)
    def run(*args, **kwargs):
        return asyncio.run(test(*args, **kwargs))
    return run


def asker(*replies):
    calls = []

    async def ask(messages):
        calls.append(messages)
        return replies[len(calls) - 1]

    return ask, calls


@sync
async def test_an_answer_with_text_is_kept():
    ask, calls = asker()
    reply = AIMessage("Fatto.", tool_calls=[BUTTONS])
    assert await with_text(TURN, reply, ask, emit=True) is reply
    assert calls == []


@sync
async def test_a_tool_call_that_goes_on_is_not_an_end():
    ask, calls = asker()
    reply = AIMessage("", tool_calls=[FIELD])
    assert await with_text(TURN, reply, ask, emit=True) is reply
    assert calls == []


@sync
async def test_text_written_earlier_in_the_turn_is_enough():
    ask, calls = asker()
    turn = [*TURN, AIMessage("Ho scritto il corso.", tool_calls=[FIELD]), ToolMessage("ok", tool_call_id="call-field")]
    reply = AIMessage("", tool_calls=[BUTTONS])
    assert await with_text(turn, reply, ask, emit=True) is reply
    assert calls == []


@sync
async def test_only_buttons_and_no_text_asks_once_and_keeps_the_buttons():
    ask, calls = asker(AIMessage("Ho inserito il corso: il modulo è pronto.", id="retry"))
    reply = await with_text(TURN, AIMessage("", tool_calls=[BUTTONS], id="first"), ask, emit=True)
    assert reply.text == "Ho inserito il corso: il modulo è pronto."
    assert [call["id"] for call in reply.tool_calls] == ["call-buttons"]
    assert reply.id == "retry"
    assert len(calls) == 1 and calls[0][:-1] == TURN
    assert calls[0][-1] == SystemMessage(content=ASK_FOR_TEXT)


@pytest.mark.parametrize("emit", [True, False])
@sync
async def test_still_no_text_gives_the_fixed_answer(monkeypatch, emit):
    sent = AsyncMock()
    monkeypatch.setattr(answer, "adispatch_custom_event", sent)
    ask, calls = asker(AIMessage(""))
    reply = await with_text(TURN, AIMessage("", id="first"), ask, emit=emit)
    assert reply.text == FALLBACK and reply.id == "first" and len(calls) == 1
    # con il guardrail che blocca, il testo fisso lo manda lui
    if emit:
        sent.assert_awaited_once_with("manually_emit_message", {"message_id": "first", "message": FALLBACK})
    else:
        sent.assert_not_awaited()


@sync
async def test_the_middleware_asks_again_without_tools():
    seen = []

    async def handler(request):
        seen.append(request)
        text = "" if len(seen) == 1 else "Fatto: il modulo è pronto."
        return SimpleNamespace(result=[AIMessage(text, tool_calls=[BUTTONS] if len(seen) == 1 else [])])

    request = SimpleNamespace(messages=TURN, tools=["set_field"])
    request.override = lambda **changes: SimpleNamespace(**{**vars(request), **changes})
    response = await AnswerWithText(emit=True).awrap_model_call(request, handler)
    assert response.result[-1].text == "Fatto: il modulo è pronto."
    assert response.result[-1].tool_calls[0]["id"] == "call-buttons"
    assert seen[1].tools == [] and seen[1].messages[-1].content == ASK_FOR_TEXT


# --- Con il grafo vero: di finto ci sono solo il modello e Jev ---------------------------------------------------

def agent_answering(monkeypatch, replies, block):
    """L'agente vero con un modello finto che dà le risposte di `replies`, una per chiamata."""
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessageChunk
    from langchain_core.outputs import ChatGenerationChunk
    from langgraph.checkpoint.memory import InMemorySaver

    from app import graph as graph_module
    from app.ag_ui.agent import UniTicketAgent
    from app.guardrail import node
    from app.guardrail.output import OutputGuard
    from helpers import FixedScores

    seen = []

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return super()._generate(messages, *args, **kwargs)

        def _stream(self, messages, *args, **kwargs):
            # il modello finto di langchain non sa trasmettere una risposta vuota: quelli veri sì, in un pezzo vuoto
            reply = self._generate(messages, *args, **kwargs).generations[0].message
            yield ChatGenerationChunk(message=AIMessageChunk(content=reply.content, id=reply.id))

    monkeypatch.setattr(graph_module, "llm", Model(messages=iter(replies)))
    monkeypatch.setattr(node, "LOG_POOL", SimpleNamespace(submit=lambda run, *args: run(*args)))
    allowed = FixedScores({"interni": 0.0})
    graph = graph_module.create_graph(checkpointer=InMemorySaver(), guard_model=allowed,
                                      output_guard=OutputGuard(allowed, block=block), input_block=True)
    return UniTicketAgent(name="uniticket", graph=graph), seen


@pytest.mark.parametrize("block", [True, False])
@pytest.mark.parametrize("category_id", [None, 5], ids=["triage", "form filler"])
def test_the_user_reads_an_answer_even_if_the_model_first_writes_nothing(monkeypatch, block, category_id):
    from test_guardrail_graph import send, user

    agent, seen = agent_answering(monkeypatch, [AIMessage(""), AIMessage("Ecco la risposta.")], block)
    text, _ = asyncio.run(send(agent, [user("scienze storiche")], category_id=category_id))
    assert text == "Ecco la risposta."
    assert len(seen) == 2 and seen[1][-1].content == ASK_FOR_TEXT


@pytest.mark.parametrize("block", [True, False])
def test_the_fixed_answer_reaches_the_user_once(monkeypatch, block):
    from test_guardrail_graph import send, user

    agent, _ = agent_answering(monkeypatch, [AIMessage(""), AIMessage("")], block)
    text, _ = asyncio.run(send(agent, [user("scienze storiche")], category_id=5))
    assert text == FALLBACK


def test_the_app_logs_every_model_answer_and_every_search():
    """Il livello di base è WARNING: le righe per ogni risposta e per ogni ricerca devono passare comunque."""
    import logging
    import subprocess
    import sys

    code = ("import app.main, logging; print(all(logging.getLogger(name).isEnabledFor(logging.INFO) for name in "
            "('app.agents.answer', 'app.tools.triage', 'app.decision.rules')))")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert result.stdout.strip().splitlines()[-1] == "True", result.stderr[-500:]
