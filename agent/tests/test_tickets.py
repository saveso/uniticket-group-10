"""Le richieste già inviate dall'utente: i tool le leggono da uniTicket e gli errori diventano risultati leggibili."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from app.client.api import UniTicketAPI
from app.client.client import UniTicketClient
from app.client.context import ConversationContext, UserContext
from app.tools import form_filler, triage
from app.tools.tickets import get_my_ticket, list_my_tickets

USER = UserContext(first_name="Mario", last_name="Rossi", email="mario.rossi@unical.it", identifier=1,
                   is_employee=False)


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
