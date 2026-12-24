"""La data di oggi arriva ai due agenti, ed è quella italiana."""

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import HumanMessage

from app import graph
from app.client.api import UniTicketAPI
from app.client.context import ConversationContext, UserContext
from app.today import today

USER = UserContext(first_name="Ciccio", last_name="Pasticcio", email="ciccio@unical.it", identifier=676767,
                   is_employee=False)


@pytest.mark.parametrize("utc, expected", [
    (datetime(2026, 12, 24, 22, 59, tzinfo=timezone.utc), "giovedì 24/12/2026"),
    (datetime(2026, 12, 24, 23, 0, tzinfo=timezone.utc), "venerdì 25/12/2026"),  # in Italia è già mezzanotte
    (datetime(2026, 7, 5, 22, 0, tzinfo=timezone.utc), "lunedì 06/07/2026"),  # d'estate le ore di differenza sono due
])
def test_today_is_the_italian_day_and_not_the_one_of_the_container(utc, expected):
    assert today(utc) == expected


@pytest.mark.parametrize("node, category_id, title", [
    ("create_triage_graph", None, "#Oggi#"),
    ("create_form_filler_agent", 7, "#Today#"),
])
def test_both_agents_are_told_which_day_it_is(monkeypatch, node, category_id, title):
    agent = AsyncMock()
    agent.ainvoke.side_effect = lambda state, context: {"messages": state["messages"]}
    monkeypatch.setattr(graph, node, lambda *_: agent)
    monkeypatch.setattr(graph, "today", lambda: "venerdì 25/12/2026")
    monkeypatch.setattr(graph.get_form_schema, "coroutine", AsyncMock(return_value={"name": "Badge", "fields": []}))

    asyncio.run(graph.create_graph().ainvoke(
        {"messages": [HumanMessage("da domani")]},
        context=ConversationContext(uniticket=AsyncMock(spec=UniTicketAPI), user=USER, category_id=category_id)))

    context = agent.ainvoke.call_args.args[0]["messages"][0]
    assert context.text.startswith(f"{title}\nvenerdì 25/12/2026\n\n")
