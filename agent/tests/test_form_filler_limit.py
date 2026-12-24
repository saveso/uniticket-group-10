import asyncio

from ag_ui.core import EventType
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langgraph.checkpoint.memory import InMemorySaver

from app import graph as graph_module
from app.ag_ui.agent import UniTicketAgent
from app.agents.form_filler import MAX_MODEL_CALLS
from app.guardrail.output import OutputGuard
from helpers import FixedScores
from test_guardrail_graph import send, user


def test_a_model_that_repeats_the_same_call_is_stopped_and_the_chat_goes_on(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)  # la ricerca risponde subito con un errore, senza rete
    looping, calls = True, []

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _stream(self, messages, *args, **kwargs):
            # il modello finto di langchain non sa trasmettere una chiamata a un tool
            reply = self._generate(messages, *args, **kwargs).generations[0].message
            yield ChatGenerationChunk(message=AIMessageChunk(content=reply.content, tool_calls=reply.tool_calls))

    def replies():
        while True:
            calls.append(1)
            assert len(calls) <= MAX_MODEL_CALLS + 1, "il form filler non si ferma"
            yield AIMessage("", tool_calls=[{"name": "search_unical_web", "args": {"query": "bando"},
                                             "id": f"call-{len(calls)}", "type": "tool_call"}]
                            ) if looping else AIMessage("Eccomi.")

    monkeypatch.setattr(graph_module, "llm", Model(messages=replies()))
    guard = FixedScores({"interni": 0.0})
    agent = UniTicketAgent(name="uniticket", graph=graph_module.create_graph(
        checkpointer=InMemorySaver(), guard_model=guard, output_guard=OutputGuard(guard, block=False, judging=False)),
        config={"recursion_limit": 12})

    events = []
    run = UniTicketAgent.run

    async def recorded(self, data):
        async for event in run(self, data):
            events.append(event.type)
            yield event

    monkeypatch.setattr(UniTicketAgent, "run", recorded)

    async def conversation():
        nonlocal looping
        first = user("compila il modulo")
        await send(agent, [first], category_id=5)
        stopped = len(calls), events[-1]
        looping = False
        return stopped, await send(agent, [first, user("ci sei?")], category_id=5)

    stopped, (text, _) = asyncio.run(conversation())

    assert stopped == (MAX_MODEL_CALLS, EventType.RUN_ERROR)
    assert text == "Eccomi."
