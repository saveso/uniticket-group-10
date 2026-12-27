import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import START, MessagesState, StateGraph

from app import graph, main
from app.client.api import UniTicketAPI
from app.client.context import ConversationContext, UserContext
from app.conversations import DAY, open_store, retention_days, shown_messages
from app.guardrail.output import OutputGuard


def call(name, call_id, **args):
    return {"name": name, "args": args, "id": call_id}


def test_only_what_the_user_saw_is_read_again_with_the_cards_of_each_turn():
    tickets = '{"tickets": [{"category_id": 3, "title": "Certificato", "structure_name": "DiSU", "url": "/t/3/"}]}'
    messages = [
        SystemMessage(content="#Form schema#", id="s1"),
        HumanMessage(content="Vorrei il certificato", id="u1"),
        AIMessage(content="", id="a0", tool_calls=[call("find_ticket_categories", "c0", query="certificato")]),
        ToolMessage(content='{"action": "PROPOSE", "categories": ["dati interni"]}', tool_call_id="c0", id="t0"),
        AIMessage(content="", id="a1", tool_calls=[call("suggest_tickets", "c1", ticket_ids=[3])]),
        ToolMessage(content=tickets, tool_call_id="c1", id="t1"),
        AIMessage(content="Ecco il modulo.", id="a2"),
        HumanMessage(content="compila", id="u2"),
        AIMessage(content="", id="a3", tool_calls=[call("set_field", "c2", field_id="nome", value="Mario"),
                                                    call("set_field", "c3", field_id="x", value="y")]),
        ToolMessage(content='{"ok": true, "field_id": "nome", "value": "Mario"}', tool_call_id="c2", id="t2"),
        ToolMessage(content='{"ok": false, "error": "campo sconosciuto"}', tool_call_id="c3", id="t3"),
        AIMessage(content="Ho compilato il nome.", id="a4"),
        HumanMessage(content="   ", id="u3"),
    ]

    assert shown_messages(messages) == [
        {"id": "u1", "role": "user", "text": "Vorrei il certificato"},
        # un turno solo, come nel widget: la ricerca (di cui il widget vede solo che è finita), le card e il testo
        {"id": "a0", "role": "assistant", "parts": [
            {"type": "tool", "id": "c0", "name": "find_ticket_categories", "result": "true"},
            {"type": "tool", "id": "c1", "name": "suggest_tickets", "result": tickets},
            {"type": "text", "text": "Ecco il modulo."},
        ]},
        {"id": "u2", "role": "user", "text": "compila"},
        {"id": "a3", "role": "assistant", "parts": [
            {"type": "tool", "id": "c2", "name": "set_field",
             "result": '{"ok": true, "field_id": "nome", "value": "Mario"}'},
            # un campo non scritto: il widget sa solo questo, come dal vivo
            {"type": "tool", "id": "c3", "name": "set_field", "result": '{"ok": false}'},
            {"type": "text", "text": "Ho compilato il nome."},
        ]},
    ]


@pytest.mark.parametrize("raw, days", [("", 30), ("7", 7), ("1", 1)])
def test_retention_days_come_from_the_environment(raw, days):
    assert retention_days({"CONVERSATION_DAYS": raw}) == days


@pytest.mark.parametrize("raw", ["0", "-3", "un mese"])
def test_a_wrong_retention_stops_the_start(raw):
    with pytest.raises(ValueError, match="CONVERSATION_DAYS"):
        retention_days({"CONVERSATION_DAYS": raw})


def echo_graph(checkpointer):
    """Un grafo minimo che risponde "ok": basta perché il checkpointer salvi la conversazione."""
    graph = StateGraph(MessagesState)
    graph.add_node("answer", lambda state: {"messages": [AIMessage(content="ok", id=f"a-{len(state['messages'])}")]})
    graph.add_edge(START, "answer")
    return graph.compile(checkpointer=checkpointer)


@pytest.mark.parametrize("on_disk", [True, False])
def test_conversations_not_used_for_the_retention_days_are_deleted(tmp_path, on_disk):
    async def run():
        async with open_store(str(tmp_path / "conversazioni.sqlite") if on_disk else "") as store:
            graph = echo_graph(store.checkpointer)
            for thread_id, used in (("vecchia", 0.0), ("recente", 29 * DAY)):
                config = {"configurable": {"thread_id": thread_id}}
                await graph.ainvoke({"messages": [HumanMessage(content="ciao", id=f"u-{thread_id}")]}, config)
                await store.touch(thread_id, now=used)

            forgotten = await store.forget_older_than(30, now=31 * DAY)

            kept = {}
            for thread_id in ("vecchia", "recente"):
                snapshot = await graph.aget_state({"configurable": {"thread_id": thread_id}})
                kept[thread_id] = [message.get("text") or message["parts"][0]["text"]
                                   for message in shown_messages((snapshot.values or {}).get("messages", []))]
            again = await store.forget_older_than(30, now=31 * DAY)
            return forgotten, kept, again

    forgotten, kept, again = asyncio.run(run())

    assert forgotten == ["vecchia"]
    assert kept["vecchia"] == []
    assert kept["recente"] == ["ciao", "ok"]
    assert again == []


def test_with_agent_db_path_the_conversations_are_saved_on_disk_and_read_again(tmp_path, monkeypatch):
    path = tmp_path / "conversazioni.sqlite"
    monkeypatch.setenv("AGENT_DB_PATH", str(path))
    saved_agent, saved_store = main.agent, main.store
    try:
        with TestClient(main.app) as client:
            # all'avvio le conversazioni passano su SQLite, nel file indicato
            assert main.store.conn is not None
            assert main.agent is not saved_agent
            response = client.get("/conversation/sconosciuta/messages", headers={"Cookie": "sessionid=x"})
        assert response.status_code == 200
        assert response.json() == {"messages": []}
        assert path.exists()
    finally:
        main.agent, main.store = saved_agent, saved_store


def test_the_messages_of_a_saved_conversation_are_read_again(monkeypatch):
    class Snapshot:
        values = {"messages": [HumanMessage(content="ciao", id="u1"), AIMessage(content="Ciao Mario!", id="a1")]}

    class Graph:
        async def aget_state(self, config):
            assert config == {"configurable": {"thread_id": "t1"}}
            return Snapshot()

    monkeypatch.setattr(main, "agent", type("Agent", (), {"graph": Graph()})())

    response = TestClient(main.app).get("/conversation/t1/messages", headers={"Cookie": "sessionid=x"})

    assert response.json() == {"messages": [
        {"id": "u1", "role": "user", "text": "ciao"},
        {"id": "a1", "role": "assistant", "parts": [{"type": "text", "text": "Ciao Mario!"}]},
    ]}


class FakeModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.mark.parametrize("category_id", [None, 7])
def test_only_the_conversation_is_saved_and_not_the_inner_steps_of_the_agents(tmp_path, monkeypatch, category_id):
    # i passi interni non li rilegge nessuno, ed erano due terzi del file
    monkeypatch.setattr(graph, "llm", FakeModel(messages=iter([AIMessage(content="Dimmi cosa ti serve.")])))
    monkeypatch.setenv("INPUT_GUARD", "off")
    monkeypatch.setattr(graph.get_form_schema, "coroutine", AsyncMock(return_value={"name": "Badge", "fields": []}))
    user = UserContext(first_name="Ada", last_name="Rossi", email="ada@example.com", is_employee=False, identifier=1)

    async def run():
        async with open_store(str(tmp_path / "conversazioni.sqlite")) as store:
            chat = graph.create_graph(checkpointer=store.checkpointer, output_guard=OutputGuard.from_mode(None, "off"))
            config = {"configurable": {"thread_id": "t"}}
            await chat.ainvoke({"messages": [HumanMessage(content="ciao", id="u1")]}, config, context=ConversationContext(
                uniticket=AsyncMock(spec=UniTicketAPI), user=user, category_id=category_id))
            assert (await chat.aget_state(config)).values["messages"][-1].text == "Dimmi cosa ti serve."
            async with store.conn.execute("SELECT DISTINCT checkpoint_ns FROM checkpoints") as cursor:
                return [row[0] for row in await cursor.fetchall()]

    assert asyncio.run(run()) == [""]
