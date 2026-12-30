import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app import graph
from app.agents.triage import decided_categories
from app.agents import triage
from app.agents.answer import ALREADY_SAID
from app.tools import triage as tools
from app.client.api import FormSchema, UniTicketAPI
from app.client.context import ConversationContext, UserContext
from helpers import URP, FirstCandidateModel, make_category

LAUREA = make_category(2, "Certificato di laurea")
TASSE = make_category(1, "Pagamento tasse")


class ScriptedModel:
    """Un LLM finto che risponde con i messaggi dati, uno per chiamata, e annota cosa ha letto."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.seen = []

    def bind_tools(self, _tools):
        return self

    # il grafo copia il modello per trattenere le risposte fino al giudizio: a quello finto non serve
    metadata = None

    def model_copy(self, update=None):
        return self

    async def ainvoke(self, messages, config=None):
        self.seen.append(messages)
        return self.replies.pop(0)


def find_call(query="certificato di laurea"):
    return AIMessage(content="", tool_calls=[
        {"name": "find_ticket_categories", "args": {"query": query}, "id": "call-find", "type": "tool_call"}])


@pytest.fixture(autouse=True)
def fake_decision_model(monkeypatch):
    monkeypatch.setattr(tools, "decision_model", FirstCandidateModel())


def run(monkeypatch, model, found, catalog_error=None):
    monkeypatch.setattr(graph, "llm", model)
    client = AsyncMock(spec=UniTicketAPI)
    # `found` può essere un errore: la ricerca non risponde
    client.search_ticket_categories.side_effect = found if isinstance(found, Exception) else [found]
    client.get_ticket_categories.return_value = [LAUREA, TASSE]
    client.get_ticket_categories.side_effect = catalog_error
    user = UserContext(first_name="Ciccio", last_name="Pasticcio", email="ciccio@unical.it",
                       identifier=676767, is_employee=False)
    state = asyncio.run(graph.create_graph().ainvoke(
        {"messages": [HumanMessage("mi serve il certificato di laurea")]},
        context=ConversationContext(uniticket=client, user=user),
    ))
    return state["messages"]


def tool_results(messages):
    return [(message.name, json.loads(message.content)) for message in messages if isinstance(message, ToolMessage)]


REQUEST = httpx.Request("GET", "http://uniticket/api/assistant/search/")


@pytest.mark.parametrize("error", [
    httpx.HTTPStatusError("503", request=REQUEST, response=httpx.Response(503, request=REQUEST)),
    httpx.ReadTimeout("troppo lento"),
    ValueError("risposta che non è JSON"),
])
def test_a_search_that_fails_does_not_end_the_turn_with_an_error(monkeypatch, error):
    model = ScriptedModel(find_call(), AIMessage("La ricerca non funziona, riprova tra poco."))

    messages = run(monkeypatch, model, error)

    failed = model.seen[-1][-1]
    assert (failed.name, failed.status) == ("find_ticket_categories", "error")
    assert "di riprovare tra poco" in failed.text
    assert messages[-1].text == "La ricerca non funziona, riprova tra poco."


def test_when_the_cards_cannot_be_shown_the_assistant_still_answers(monkeypatch):
    model = ScriptedModel(find_call(), AIMessage("Ti serve «Certificato di laurea», riprova tra poco."))

    messages = run(monkeypatch, model, [LAUREA], catalog_error=httpx.ConnectError("giù"))

    failed = model.seen[-1][-1]
    assert (failed.name, failed.status) == ("suggest_tickets", "error")
    assert messages[-1].text == "Ti serve «Certificato di laurea», riprova tra poco."


def test_the_agents_are_told_which_form_is_open():
    assert graph.open_form({"name": "Certificato di laurea", "structure_name": "DiBEST", "fields": []}) == (
        "«Certificato di laurea» (DiBEST)")
    # nessun modulo aperto, oppure schema non letto: gli agenti vanno avanti senza saperlo
    assert graph.open_form(None) == graph.open_form({"error": "non raggiungibile", "status": 503}) == ""


def test_graph_config_schema_is_json_schema_compatible():
    compiled = graph.create_graph()

    assert isinstance(compiled.get_config_jsonschema(), dict)


def test_a_proposal_shows_the_decided_cards_and_then_the_assistant_answers(monkeypatch):
    model = ScriptedModel(find_call(), AIMessage("Ecco il modulo per il certificato."))

    messages = run(monkeypatch, model, [LAUREA, TASSE])

    results = tool_results(messages)
    assert [name for name, _ in results] == ["find_ticket_categories", "suggest_tickets"]
    assert [ticket["category_id"] for ticket in results[1][1]["tickets"]] == [2]
    assert messages[-1].content == "Ecco il modulo per il certificato."
    # L'assistente scrive la risposta dopo aver visto la decisione e le card.
    assert isinstance(model.seen[-1][-1], ToolMessage)


def test_two_requests_searched_together_show_the_cards_of_both():
    def found(call_id, *categories):
        return ToolMessage(json.dumps({"action": "PROPOSE", "categories": [{"id": category} for category in categories]}),
                           name="find_ticket_categories", tool_call_id=call_id)

    def cards(*results):
        return [category["id"] for category in decided_categories([HumanMessage("due cose"), find_call(), *results])]

    assert cards(found("a", 2, 5), found("b", 1, 2)) == [2, 1, 5]
    # il widget ne mostra tre: con tre della prima richiesta la seconda non si vedrebbe
    assert cards(found("a", 33, 295, 431), found("b", 79)) == [33, 79, 295, 431]
    assert cards(found("a", 33, 295, 431)) == [33, 295, 431]
    # una delle due non c'è nel catalogo: la card dell'altra si vede lo stesso
    assert cards(found("a", 2), found("b")) == [2]


def test_after_the_reply_buttons_the_turn_ends_without_writing_the_answer_again(monkeypatch):
    buttons = AIMessage("Quale delle due situazioni riguarda il tuo problema?", tool_calls=[
        {"name": "suggest_follow_up_suggestions", "id": "call-buttons", "type": "tool_call",
         "args": {"suggestions": [{"title": "Wifi", "prompt": "Il wifi non va"}]}}])
    model = ScriptedModel(find_call(), buttons, AIMessage("Quale delle due situazioni riguarda il tuo problema?"))

    messages = run(monkeypatch, model, [LAUREA, TASSE])

    assert len(model.seen) == 2
    assert [m.text for m in messages if isinstance(m, AIMessage) and m.text] == [buttons.text]


def test_after_a_text_written_with_a_search_the_triage_is_told_not_to_repeat_it(monkeypatch):
    search = AIMessage("Cerco il modulo per il certificato.", tool_calls=find_call().tool_calls)
    model = ScriptedModel(search, AIMessage("Eccolo nelle card."))

    run(monkeypatch, model, [LAUREA, TASSE])

    assert model.seen[0][-1].content != ALREADY_SAID
    assert model.seen[-1][-1].content == ALREADY_SAID


def test_without_categories_no_cards_are_shown(monkeypatch):
    model = ScriptedModel(find_call(), AIMessage("Nel catalogo non c'è un servizio adatto."))

    messages = run(monkeypatch, model, [])

    assert [name for name, _ in tool_results(messages)] == ["find_ticket_categories"]
    assert messages[-1].content == "Nel catalogo non c'è un servizio adatto."


def test_who_does_not_find_a_form_sees_the_card_to_ask_the_urp(monkeypatch):
    model = ScriptedModel(find_call(), AIMessage("Non c'è un modulo: puoi chiedere all'URP."))
    monkeypatch.setattr(graph, "llm", model)
    client = AsyncMock(spec=UniTicketAPI)
    client.search_ticket_categories.return_value = []
    client.get_ticket_categories.return_value = [LAUREA, URP]
    nothing_found = ToolMessage(json.dumps({"action": "ASK", "categories": [], "nothing_found": True}),
                                name="find_ticket_categories", tool_call_id="call-first")
    user = UserContext(first_name="Ciccio", last_name="Pasticcio", email="ciccio@unical.it", identifier=676767,
                       is_employee=False)

    state = asyncio.run(graph.create_graph().ainvoke({"messages": [
        HumanMessage("vorrei una cosa"), find_call().model_copy(update={"tool_calls": [
            {"name": "find_ticket_categories", "args": {"query": "una cosa"}, "id": "call-first", "type": "tool_call"}]}),
        nothing_found, AIMessage("Non l'ho trovata. Che cosa devi ottenere?"), HumanMessage("proprio quella")]},
        context=ConversationContext(uniticket=client, user=user)))

    results = tool_results(state["messages"])
    assert [name for name, _ in results] == ["find_ticket_categories", "find_ticket_categories", "suggest_tickets"]
    assert results[1][1]["action"] == "NO_MATCH"
    assert [ticket["url"] for ticket in results[2][1]["tickets"]] == ["/tickets/new/urp/richieste-urp/"]
    assert state["messages"][-1].content == "Non c'è un modulo: puoi chiedere all'URP."


def test_without_a_tool_call_the_assistant_just_answers(monkeypatch):
    model = ScriptedModel(AIMessage("Ciao! Di cosa hai bisogno?"))

    messages = run(monkeypatch, model, [LAUREA])

    assert tool_results(messages) == []
    assert messages[-1].content == "Ciao! Di cosa hai bisogno?"


def test_the_cards_are_shown_even_if_another_tool_answered_last():
    found = ToolMessage(content=json.dumps({"action": "PROPOSE", "categories": [{"id": 2}]}),
                        name="find_ticket_categories", tool_call_id="call-find")
    schema = ToolMessage(content="{}", name="get_form_schema", tool_call_id="call-schema")
    calls = AIMessage(content="", tool_calls=[
        {"name": "find_ticket_categories", "args": {"query": "laurea"}, "id": "call-find", "type": "tool_call"},
        {"name": "get_form_schema", "args": {"ticket_id": 2}, "id": "call-schema", "type": "tool_call"}])

    state = {"messages": [HumanMessage("certificato di laurea"), calls, found, schema]}

    assert triage.after_tools(state) == "propose"
    assert triage.propose(state)["messages"][0].tool_calls[0]["args"] == {"ticket_ids": [2]}


def test_an_earlier_search_does_not_show_its_cards_again():
    found = ToolMessage(content=json.dumps({"action": "PROPOSE", "categories": [{"id": 2}]}),
                        name="find_ticket_categories", tool_call_id="call-find")
    suggested = ToolMessage(content="{}", name="suggest_tickets", tool_call_id="call-suggest")
    state = {"messages": [find_call(), found, AIMessage(content="", tool_calls=[
        {"name": "suggest_tickets", "args": {"ticket_ids": [2]}, "id": "call-suggest", "type": "tool_call"}]),
        suggested]}

    assert triage.after_tools(state) == "assistant"


class PassesOn(BaseChatModel):
    """Modello finto che, finché ha il tool per farlo, passa il messaggio all'altro agente."""

    handoff: str = ""
    calls: list = []

    @property
    def _llm_type(self):
        return "passes-on"

    def bind_tools(self, tools, **kwargs):
        name = next((tool.name for tool in tools if tool.name.endswith("_handoff")), "")
        return self.model_copy(update={"handoff": name})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls.append(self.handoff)
        call = {"name": self.handoff, "args": {}, "id": f"call-{len(self.calls)}", "type": "tool_call"}
        answer = AIMessage("", tool_calls=[call]) if self.handoff else AIMessage("Che cosa ti serve?")
        return ChatResult(generations=[ChatGeneration(message=answer)])


@pytest.mark.parametrize("first, second", [("form_filler_agent", "triage_agent"), ("triage_agent", "form_filler_agent")])
def test_two_agents_that_keep_passing_a_message_still_answer_the_user(monkeypatch, first, second):
    model = PassesOn(calls=[])
    monkeypatch.setattr(graph, "llm", model)
    api = AsyncMock(spec=UniTicketAPI)
    api.get_form_schema.return_value = FormSchema.model_validate({
        "category_id": 7, "module_id": 1, "name": "Prova", "structure_name": "Ufficio", "fields": [
            {"id": "motivo", "label": "Motivo", "type": "text", "required": True, "disabled": False,
             "initial_value": None, "constraints": {}}]})
    user = UserContext(first_name="Ada", last_name="Bianchi", email="ada@example.com", identifier=1, is_employee=False)

    # il limite è quello di main.py
    state = asyncio.run(graph.create_graph(guard_model=object(), input_block=False,
                                           output_guard=graph.OutputGuard.from_mode(None, "off")).ainvoke(
        {"messages": [HumanMessage("un altro modulo")], "current_agent": first, "category_id": 7},
        config={"recursion_limit": 12}, context=ConversationContext(uniticket=api, user=user, category_id=7)))

    assert state["messages"][-1].text == "Che cosa ti serve?"
    assert state["current_agent"] == second
    # il primo passa, il secondo ci prova una volta e poi risponde
    assert len(model.calls) == 3 and model.calls[-1] == ""
