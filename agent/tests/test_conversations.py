import asyncio

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import START, MessagesState, StateGraph

from app import main
from app.conversations import DAY, open_store, retention_days, shown_messages


def test_only_what_the_user_saw_is_read_again():
    messages = [
        SystemMessage(content="#Form schema#", id="s1"),
        HumanMessage(content="Vorrei il certificato", id="u1"),
        AIMessage(content="", id="a0", tool_calls=[{"name": "set_field", "args": {}, "id": "c1"}]),
        ToolMessage(content='{"ok": true}', tool_call_id="c1", id="t1"),
        AIMessage(content="Ho compilato il nome.", id="a1"),
        HumanMessage(content="   ", id="u2"),
    ]

    assert shown_messages(messages) == [
        {"id": "u1", "role": "user", "text": "Vorrei il certificato"},
        {"id": "a1", "role": "assistant", "text": "Ho compilato il nome."},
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
                kept[thread_id] = shown_messages((snapshot.values or {}).get("messages", []))
            again = await store.forget_older_than(30, now=31 * DAY)
            return forgotten, kept, again

    forgotten, kept, again = asyncio.run(run())

    assert forgotten == ["vecchia"]
    assert kept["vecchia"] == []
    assert [message["text"] for message in kept["recente"]] == ["ciao", "ok"]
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

    assert response.json() == {"messages": [{"id": "u1", "role": "user", "text": "ciao"},
                                            {"id": "a1", "role": "assistant", "text": "Ciao Mario!"}]}
