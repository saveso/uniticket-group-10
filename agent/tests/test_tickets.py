"""Le richieste già inviate dall'utente: i tool le leggono da uniTicket e gli errori diventano risultati leggibili."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from app import graph
from app.agents import requests
from app.agents.requests import READ_FROM
from app.client.api import FormSchema, UniTicketAPI
from app.client.client import UniTicketClient
from app.client.context import ConversationContext, UserContext
from app.tools import form_filler, triage
from app.tools.tickets import get_my_ticket, list_my_tickets
from helpers import FixedScores

USER = UserContext(first_name="Mario", last_name="Rossi", email="mario.rossi@unical.it", identifier=1,
                   is_employee=False)


def read_requests(messages):
    return asyncio.run(requests.read_requests(messages))


def run(tool, args, client):
    workflow = StateGraph(MessagesState, context_schema=ConversationContext)
    workflow.add_node("tools", ToolNode([tool]))
    workflow.add_edge(START, "tools")
    workflow.add_edge("tools", END)
    call = {"name": tool.name, "args": args, "id": "call-1", "type": "tool_call"}
    result = asyncio.run(workflow.compile().ainvoke({"messages": [AIMessage(content="", tool_calls=[call])]},
                                                    context=ConversationContext(uniticket=client, user=USER)))
    return json.loads(result["messages"][-1].content)


def test_both_agents_can_read_the_user_requests():
    for tools in (triage.triage_tools, form_filler.form_filler_tools):
        assert list_my_tickets in tools and get_my_ticket in tools


def test_the_tools_read_the_requests_of_the_user():
    client = AsyncMock(spec=UniTicketAPI)
    client.get_user_tickets.return_value = {"count": 1, "tickets": [{"code": "abc", "status": "chiuso"}]}
    client.get_user_ticket.return_value = {"code": "abc", "messages": []}

    assert run(list_my_tickets, {"only_open": True}, client)["count"] == 1
    client.get_user_tickets.assert_awaited_once_with(open_only=True)
    assert run(get_my_ticket, {"code": "abc"}, client)["code"] == "abc"
    client.get_user_ticket.assert_awaited_once_with("abc")


def test_errors_reach_the_model_without_internal_details():
    client = AsyncMock(spec=UniTicketAPI)
    request = httpx.Request("GET", "http://uniticket.test/")
    for status in (404, 500):
        response = httpx.Response(status, request=request)
        client.get_user_ticket.side_effect = httpx.HTTPStatusError("Dettaglio privato", request=request,
                                                                   response=response)
        result = run(get_my_ticket, {"code": "abc"}, client)
        assert result["status"] == status and "Dettaglio privato" not in result["error"]
        # 404: la richiesta non è sua o non esiste, e il modello può dirlo così
        assert ("codice" in result["error"]) == (status == 404)
    client.get_user_tickets.side_effect = httpx.ConnectError("Dettaglio privato")
    assert run(list_my_tickets, {}, client)["status"] == 503


def test_the_client_keeps_the_code_inside_the_tickets_address():
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append((request.url.raw_path.decode(), request.url.params.get("open")))
        return httpx.Response(200, json={})

    client = UniTicketClient.__new__(UniTicketClient)
    client._client = httpx.AsyncClient(base_url="http://uniticket/api/", transport=httpx.MockTransport(handler))

    asyncio.run(client.get_user_tickets(open_only=True))
    asyncio.run(client.get_user_tickets())
    asyncio.run(client.get_user_ticket("../categories"))

    assert paths == [("/api/assistant/tickets/?open=1", "1"), ("/api/assistant/tickets/", None),
                     ("/api/assistant/tickets/..%2Fcategories/", None)]


@pytest.mark.parametrize("text", [
    "A che punto sono le mie richieste?", "Ci sono novità sull'ultima?", "la segreteria mi ha risposto?",
    "Mi hanno già risposto?", "qual è lo stato della mia pratica", "Perché avete chiuso il mio ticket?",
    "vorrei vedere le richieste che ho inviato", "ho già mandato una richiesta, dov'è finita?",
    "la mia richiesta è stata accettata?", "What's the status of my requests?", "Any news on my ticket?",
    "Has the office replied?", "la mia domanda è stata approvata?", "vorrei sapere lo stato della domanda",
    "è stata accettata la domanda di rimborso?", "quando mi risponderanno?", "hai notizie della pratica 123?",
])
def test_without_jev_the_requests_are_read_when_the_words_ask_about_them(text):
    assert read_requests([HumanMessage(text)]).tool_calls[0]["name"] == "list_my_tickets"


@pytest.mark.parametrize("text", [
    "Mi serve un certificato di iscrizione", "Vorrei fare una richiesta di rimborso", "ho un problema con le tasse",
    "La mia richiesta riguarda la mensa", "la mia richiesta è un certificato di laurea", "Quale modulo ho aperto?",
    "Il mio telefono è 333 1234567", "devo segnalare una barriera architettonica", "My request is about housing",
    "Trova la richiesta adatta a questo documento", "Ho una domanda: come pago le tasse?",
    "la mia domanda è come si paga la mensa", "Vorrei presentare la domanda di laurea",
    "Quando scade la domanda per la borsa di studio?",
])
def test_without_jev_a_new_need_does_not_read_the_requests(text):
    assert read_requests([HumanMessage(text)]) is None


def test_jev_decides_whether_the_user_asks_about_the_requests(monkeypatch):
    # le parole non riconoscono la prima frase e riconoscono la seconda: conta la stima di Jev
    for text, score, read in (("quali richieste mie ci sono?", READ_FROM, True),
                              ("a che punto sono le mie richieste?", READ_FROM - 0.01, False)):
        jev = FixedScores({"richieste_inviate": score})
        monkeypatch.setattr(requests, "jev_requests", jev)
        assert (read_requests([HumanMessage(text)]) is not None) is read
        assert jev.received == text


def test_jev_is_not_asked_without_a_new_message_of_the_user(monkeypatch):
    jev = FixedScores({"richieste_inviate": 1.0})
    monkeypatch.setattr(requests, "jev_requests", jev)
    for messages in ([], [HumanMessage(" ")], [HumanMessage("le mie richieste?"), AIMessage("Ne hai una.")]):
        assert read_requests(messages) is None
    assert jev.received is None


def test_the_requests_are_read_once_in_a_turn():
    question = HumanMessage("a che punto sono le mie richieste?")
    call = read_requests([question])
    assert read_requests([question, call, ToolMessage("{}", tool_call_id=call.tool_calls[0]["id"])]) is None


@pytest.mark.parametrize("category_id", [None, 5])  # senza modulo risponde il triage, con un modulo il form filler
def test_the_model_answers_only_after_the_code_read_the_requests(monkeypatch, category_id):
    seen = []

    class Model(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return super()._generate(messages, *args, **kwargs)

    monkeypatch.setattr(graph, "llm", Model(messages=iter([AIMessage("Ne hai una, chiusa.")])))
    client = AsyncMock(spec=UniTicketAPI)
    client.get_user_tickets.return_value = {"count": 1, "tickets": [{"code": "abc", "url": "/tickets/abc/"}]}
    client.get_form_schema.return_value = FormSchema(category_id=5, module_id=1, fields=[])
    state = asyncio.run(graph.create_graph().ainvoke(
        {"messages": [HumanMessage("a che punto sono le mie richieste?")]},
        context=ConversationContext(uniticket=client, user=USER, category_id=category_id)))

    client.get_user_tickets.assert_awaited_once_with(open_only=False)
    assert len(seen) == 1 and any("/tickets/abc/" in message.text for message in seen[0])
    assert [message.type for message in state["messages"]] == ["human", "ai", "tool", "ai"]
