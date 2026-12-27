"""Una risposta non può dire di aver compilato o allegato se in quel turno non ha chiamato il tool."""

import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.agents.form_filler import CLAIMS, CheckClaims, claims, unbacked_claims
from app.forms.progress import form_progress


def item(id, type="text", required=True):
    return {"id": id, "label": id.capitalize(), "type": type, "required": required, "constraints": {}}


SCHEMA = {"fields": [item("nome"), item("codice_fiscale"), item("autocertificazione", "file")]}
EMPTY = form_progress(SCHEMA, {})
FILLED = form_progress(SCHEMA, {"nome": "Mario Rossi", "codice_fiscale": "RSSMRA02B14D086U"})
TURN = [HumanMessage("aiutami a compilare ed allegalo anche nel form")]
CLAIM = AIMessage("Ho compilato il modulo con i dati del documento:\n- Nome: Mario Rossi\n- Codice fiscale: RSSMRA02B14D086U")


@pytest.mark.parametrize("text, said", [
    ("Ho compilato il modulo con i dati del documento.", True),
    ("Ora i dati sono compilati. Ho inserito l'e-mail.", True),
    ("I have filled in your name.", True),
    ("Non ho compilato il corso, perché il documento non lo dice.", False),
    ("Il campo del corso non l'ho compilato.", False),
    ("Mi dici il tuo indirizzo e-mail?", False),
    # con un avverbio in mezzo: "Ho anche allegato" era sfuggito, e l'allegato è arrivato un turno dopo
    ("Ho inoltre inserito il cellulare.", True),
    ("Ho già compilato nome ed email.", True),
    ("I have also filled in your phone.", True),
])
def test_what_counts_as_saying_it_filled_the_form(text, said):
    assert claims(text, CLAIMS["set_field"]) is said


@pytest.mark.parametrize("text, said", [
    ("Ho allegato il file al campo Autocertificazione.", True),
    ("Ho anche allegato il file al campo \"Autocertificazione degli esami sostenuti\".", True),
    ("I have also attached the document.", True),
    ("Non l'ho allegato: puoi farlo dalla pagina.", False),
    # il "non" più lontano da "ho": scambiati per un "ho allegato", facevano riscrivere una risposta vera
    ("È di un'altra persona, quindi non lo ho allegato.", False),
    ("Non ho usato i suoi dati né l'ho allegato.", False),
    ("Ho un allegato da chiederti: il programma degli esami.", False),
    ("Ho il documento allegato alla chat, ma non è quello giusto.", False),
])
def test_what_counts_as_saying_it_attached_the_document(text, said):
    assert claims(text, CLAIMS["attach_document"]) is said


def test_a_claim_without_set_field_in_the_turn_is_caught():
    assert unbacked_claims(TURN, CLAIM, EMPTY) == ["set_field"]


def test_a_claim_after_set_field_in_the_same_turn_is_true():
    call = {"name": "set_field", "args": {"field_id": "nome", "value": "Mario Rossi"}, "id": "c1"}
    turn = [*TURN, AIMessage("", tool_calls=[call]), ToolMessage("ok", tool_call_id="c1")]
    assert unbacked_claims(turn, CLAIM, EMPTY) == []


def test_set_field_in_an_earlier_turn_does_not_count():
    call = {"name": "set_field", "args": {"field_id": "nome", "value": "Mario Rossi"}, "id": "c1"}
    earlier = [HumanMessage("ciao"), AIMessage("", tool_calls=[call]), ToolMessage("ok", tool_call_id="c1")]
    assert unbacked_claims([*earlier, *TURN], CLAIM, EMPTY) == ["set_field"]


def test_with_nothing_left_to_fill_saying_so_is_fine():
    done = form_progress({"fields": SCHEMA["fields"][:2]}, {"nome": "Mario Rossi", "codice_fiscale": "X"})
    assert unbacked_claims(TURN, CLAIM, done) == []


def test_saying_it_attached_without_attach_document_is_caught():
    answer = AIMessage("Ho allegato il file come autocertificazione.")
    assert unbacked_claims(TURN, answer, FILLED) == ["attach_document"]


def test_an_answer_that_goes_on_with_tools_is_not_judged_yet():
    call = {"name": "set_field", "args": {"field_id": "nome", "value": "Mario Rossi"}, "id": "c1"}
    assert unbacked_claims(TURN, AIMessage("Ho compilato il nome.", tool_calls=[call]), EMPTY) == []


def test_an_answer_that_ends_the_turn_with_reply_buttons_is_judged():
    # i pulsanti chiudono il turno: "ho inserito… e allegato" con i soli pulsanti era passato senza controllo
    buttons = {"name": "suggest_follow_up_suggestions", "args": {"suggestions": []}, "id": "b1"}
    answer = AIMessage("Ho inserito il nome e ho allegato il file.", tool_calls=[buttons])
    assert unbacked_claims(TURN, answer, EMPTY) == ["set_field", "attach_document"]


def run(first, second, state, messages=TURN):
    seen = []

    async def handler(request):
        seen.append(request)
        return SimpleNamespace(result=[first if len(seen) == 1 else second])

    request = SimpleNamespace(messages=messages, state=state)
    request.override = lambda **changes: SimpleNamespace(**{**vars(request), **changes})
    return asyncio.run(CheckClaims().awrap_model_call(request, handler)), seen


def test_a_claim_about_a_row_added_to_a_table_is_caught_too():
    # la seconda riga non è nello schema: con i CFU mancanti il modulo risultava completo, e la frase falsa passava
    schema = {"fields": [{**item(f"esami-0-{column}"), "table": "esami"} for column in ("nome", "cfu")]}
    values = {"esami-0-nome": "Algoritmi", "esami-0-cfu": "6", "esami-1-nome": "Reti"}
    call = {"name": "set_field", "args": {"field_id": "esami-1-cfu", "value": "9"}, "id": "c1"}
    fixed = AIMessage("", tool_calls=[call])
    response, seen = run(AIMessage("Ho inserito 9 CFU nella seconda riga."), fixed, {"form_schema": schema, "form_fields": values})
    assert response.result[-1] is fixed and len(seen) == 2


def test_the_model_is_told_once_and_its_new_answer_takes_the_place_of_the_claim():
    call = {"name": "set_field", "args": {"field_id": "nome", "value": "Mario Rossi"}, "id": "c1"}
    fixed = AIMessage("", tool_calls=[call])
    response, seen = run(CLAIM, fixed, {"form_schema": SCHEMA, "form_fields": {}})
    assert response.result[-1] is fixed
    assert len(seen) == 2 and seen[1].messages[-2] is CLAIM
    note = seen[1].messages[-1]
    assert isinstance(note, SystemMessage) and "did not call set_field" in note.content


def test_the_claim_is_shown_again_without_its_reply_buttons():
    buttons = {"name": "suggest_follow_up_suggestions", "args": {"suggestions": []}, "id": "b1"}
    claim = AIMessage(CLAIM.text, tool_calls=[buttons])
    response, seen = run(claim, AIMessage("Mi dici il tuo nome?"), {"form_schema": SCHEMA, "form_fields": {}})
    shown = seen[1].messages[-2]
    assert shown.text == CLAIM.text and shown.tool_calls == []


@pytest.mark.parametrize("value, kept", [("Mario Rossi", True), ("Anna Rossi", False)])
def test_the_first_answer_stays_if_the_model_only_rewrites_what_was_already_in_the_form(value, kept):
    # "ho già inserito il nome" era vero, e la risposta diceva anche cosa ha scritto l'ufficio
    first = AIMessage("L'ufficio chiede la ricevuta entro il 15 gennaio. Ho già inserito il tuo nome.")
    call = {"name": "set_field", "args": {"field_id": "nome", "value": value}, "id": "c1"}
    response, _ = run(first, AIMessage("Ho inserito il nome.", tool_calls=[call]),
                      {"form_schema": SCHEMA, "form_fields": {"nome": "Mario Rossi"}})
    assert (response.result[-1].text == first.text) is kept
    assert [made["id"] for made in response.result[-1].tool_calls] == ["c1"]


@pytest.mark.parametrize("value, calls", [("Mario Rossi", 0), ("Anna Rossi", 1)])
def test_after_a_kept_answer_the_turn_ends_without_the_model(value, calls):
    call = {"name": "set_field", "args": {"field_id": "nome", "value": value}, "id": "c1"}
    state = {"form_schema": SCHEMA, "form_fields": {"nome": "Mario Rossi"}}
    kept = run(AIMessage("Sì, ti hanno risposto. Ho già inserito il nome."), AIMessage("", tool_calls=[call]), state)[0].result[-1]
    after = [*TURN, kept, ToolMessage("{}", tool_call_id="c1")]
    response, seen = run(AIMessage("Mi dici il codice fiscale?"), None, state, after)
    assert len(seen) == calls and bool(response.result[-1].text) is bool(calls)
    # al messaggio dopo il modello risponde di nuovo
    assert len(run(AIMessage("Mi dici il codice fiscale?"), None, state, [*after, HumanMessage("ok")])[1]) == 1


def test_a_true_answer_passes_untouched():
    answer = AIMessage("Mi dici il tuo codice fiscale?")
    response, seen = run(answer, None, {"form_schema": SCHEMA, "form_fields": {}})
    assert response.result[-1] is answer and len(seen) == 1


# --- Con il grafo vero: di finto ci sono solo il modello, Jev e uniTicket ---------------------------------------

@pytest.mark.parametrize("block", [True, False])
def test_with_the_real_graph_the_model_is_told_before_the_turn_ends(monkeypatch, block):
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4

    from ag_ui.core import EventType, RunAgentInput
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langgraph.checkpoint.memory import InMemorySaver

    from app import graph as graph_module
    from app.ag_ui.agent import UniTicketAgent
    from app.client.api import UniTicketAPI
    from app.client.context import ConversationContext, UserContext
    from app.guardrail import node
    from app.guardrail.output import OutputGuard
    from helpers import FixedScores
    from test_guardrail_graph import user

    seen = []

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return super()._generate(messages, *args, **kwargs)

    replies = [AIMessage("Ho compilato il nome."), AIMessage("Mi dici il tuo codice fiscale?")]
    monkeypatch.setattr(graph_module, "llm", Model(messages=iter(replies)))
    monkeypatch.setattr(node, "LOG_POOL", SimpleNamespace(submit=lambda run, *args: run(*args)))
    allowed = FixedScores({"interni": 0.0})
    graph = graph_module.create_graph(checkpointer=InMemorySaver(), guard_model=allowed,
                                      output_guard=OutputGuard(allowed, block=block), input_block=True)
    agent = UniTicketAgent(name="uniticket", graph=graph)
    api = Mock(spec=UniTicketAPI)
    api.get_form_schema = AsyncMock(return_value=SimpleNamespace(fields=SCHEMA["fields"], model_dump=lambda **k: SCHEMA))
    person = UserContext(first_name="Mario", last_name="Rossi", email="mario@unical.it", identifier=1, is_employee=False)
    data = RunAgentInput(thread_id="t", run_id=str(uuid4()), messages=[user("compila il modulo")], state={}, tools=[],
                         context=[], forwarded_props={})

    async def go():
        context = ConversationContext(uniticket=api, user=person, category_id=5)
        return [event async for event in agent.for_request(context).run(data)]

    events = asyncio.run(go())
    text = "".join(event.delta for event in events if event.type == EventType.TEXT_MESSAGE_CONTENT)
    assert len(seen) == 2 and "did not call set_field" in seen[1][-1].content
    # con il guardrail che blocca la frase sbagliata non esce mai; in solo log è già uscita mentre la scriveva
    assert text == ("Mi dici il tuo codice fiscale?" if block else "Ho compilato il nome.Mi dici il tuo codice fiscale?")
