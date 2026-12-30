import asyncio
import json
import re
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from types import SimpleNamespace
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command

from app import conversation
from app.agents.form_filler import FormFillerState
from app.tools import form_filler, shared, triage as tools
from app.client.api import FormField, FormSchema, UniTicketAPI
from app.client.context import ConversationContext, MemoryContext, UserContext
from app.decision import Estimate
from helpers import URP, FirstCandidateModel, make_category


@pytest.fixture(autouse=True)
def fake_decision_model(monkeypatch):
    """Sostituisce Jev con un modello finto: i test non hanno bisogno del server."""
    model = FirstCandidateModel()
    monkeypatch.setattr(tools, "decision_model", model)
    return model


@pytest.fixture
def find_graph():
    workflow = StateGraph(MessagesState, context_schema=ConversationContext)
    workflow.add_node("tools", ToolNode([tools.find_ticket_categories]))
    workflow.add_edge(START, "tools")
    workflow.add_edge("tools", END)
    return workflow.compile()


@pytest.fixture
def set_field_graph():
    workflow = StateGraph(MessagesState, context_schema=ConversationContext)
    workflow.add_node("tools", ToolNode([form_filler.set_field]))
    workflow.add_edge(START, "tools")
    workflow.add_edge("tools", END)
    return workflow.compile()


def run_find(graph, found, excluded=None, history=(), query="certificato di laurea", remembered=None, catalog=(URP,),
             is_employee=True):
    client = AsyncMock(spec=UniTicketAPI)
    client.search_ticket_categories.return_value = found
    # `catalog` può essere un errore: il catalogo non risponde
    client.get_ticket_categories.side_effect = catalog if isinstance(catalog, Exception) else [list(catalog)]
    args = {"query": query}
    if excluded is not None:
        args["excluded_category_ids"] = excluded
    call = {"name": "find_ticket_categories", "args": args, "id": "call-1", "type": "tool_call"}
    state = asyncio.run(graph.ainvoke(
        {"messages": [*history, AIMessage(content="", tool_calls=[call])]},
        context=ConversationContext(
                uniticket=client,
                user=UserContext(
                    first_name="Ciccio",
                    last_name="Pasticcio",
                    email="ciccio.pasticcio@unical.it",
                    identifier=676767,
                    is_employee=is_employee,
                    memory=MemoryContext(enabled=True, values=remembered) if remembered else None,
                ),
            )
    ))
    return json.loads(state["messages"][-1].content), client


def run_set_field(client, field_id, value, category_id=10,
                  state_form_fields=None, overwrite=False, state_schema=None):
    context = ConversationContext(
        uniticket=client,
        user=UserContext(
            first_name="Ciccio",
            last_name="Pasticcio",
            email="ciccio.pasticcio@unical.it",
            identifier=676767,
            is_employee=True,
        ),
        category_id=category_id,
    )

    current_fields = state_form_fields or {}
    runtime = SimpleNamespace(
        context=context,
        state={"form_fields": current_fields, **({"form_schema": state_schema} if state_schema else {})},
        tool_call_id="call-set-field",
    )

    result = asyncio.run(
        form_filler.set_field.coroutine(field_id, value, runtime, overwrite=overwrite)
    )

    return result, context


def get_set_field_result(state):
    tool_message = next(
        message
        for message in reversed(state["messages"])
        if isinstance(message, ToolMessage)
        and message.tool_call_id == "call-set-field"
    )

    try:
        return json.loads(tool_message.content)
    except (json.JSONDecodeError, TypeError):
        return None


def make_field(
    field_id: str,
    label: str = "Email",
    field_type: str = "email",
    required: bool = True,
    disabled: bool = False,
    constraints: dict | None = None,
) -> FormField:
    return FormField(
        id=field_id,
        label=label,
        type=field_type,
        required=required,
        constraints=constraints or {},
        initial_value=None,
        disabled=disabled,
    )


def test_triage_has_search_and_shared_tools():
    tool_names = {tool.name for tool in tools.triage_tools}
    assert "get_form_schema" not in tool_names  # lo usa il grafo, non il modello
    assert {
        "find_ticket_categories",
        "suggest_follow_up_suggestions",
        "search_unical_web",
        "form_filling_handoff",
    }.issubset(tool_names)


def test_both_agents_get_the_official_unical_web_search_tool():
    assert shared.search_unical_web in tools.triage_tools
    assert shared.search_unical_web in form_filler.form_filler_tools


def test_unical_web_search_restricts_domains_in_tavily(monkeypatch):
    client = AsyncMock()
    client.search.return_value = {
        "results": [
            {"title": "Official", "url": "https://demacs.unical.it/about", "content": "UniCal"},
            {"title": "UniCal root", "url": "https://unical.it/page", "content": "Official root"},
            {"title": "Lookalike", "url": "https://unical.it.example.org/page", "content": "Not UniCal"},
            {"title": "Other", "url": "https://example.org/page", "content": "External"},
            {"title": "HTTP", "url": "http://unical.it/page", "content": "Not HTTPS"},
        ]
    }
    client.__aenter__.return_value = client
    monkeypatch.setattr(shared, "AsyncTavilyClient", lambda **kwargs: client)
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")

    results = asyncio.run(shared.search_unical_web.coroutine("DeMaCS"))

    assert results == [
        {"title": "Official", "url": "https://demacs.unical.it/about", "content": "UniCal"},
        {"title": "UniCal root", "url": "https://unical.it/page", "content": "Official root"},
    ]
    client.search.assert_awaited_once_with(
        query="DeMaCS",
        include_domains=["unical.it"],
        include_domains_mode="restrict",
        max_results=5,
        search_depth="basic",
    )



def test_a_failed_web_search_reaches_the_model_instead_of_ending_the_answer(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    without_key = asyncio.run(shared.search_unical_web.ainvoke({"query": "DeMaCS"}))

    client = AsyncMock()
    client.search.side_effect = httpx.ConnectError("down")
    client.__aenter__.return_value = client
    monkeypatch.setattr(shared, "AsyncTavilyClient", lambda **kwargs: client)
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")
    unreachable = asyncio.run(shared.search_unical_web.ainvoke({"query": "DeMaCS"}))

    client.search.side_effect = None
    client.search.return_value = {"answer": "no results key"}
    invalid = asyncio.run(shared.search_unical_web.ainvoke({"query": "DeMaCS"}))

    assert "TAVILY_API_KEY" in without_key
    assert "non ha risposto" in unreachable
    assert "non valida" in invalid


def test_the_tool_node_turns_a_failed_web_search_into_an_error_result(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    call = {"name": "search_unical_web", "args": {"query": "DeMaCS"}, "id": "call-web", "type": "tool_call"}

    workflow = StateGraph(MessagesState)
    workflow.add_node("tools", ToolNode([shared.search_unical_web]))
    workflow.add_edge(START, "tools")
    workflow.add_edge("tools", END)

    state = asyncio.run(workflow.compile().ainvoke({"messages": [AIMessage(content="", tool_calls=[call])]}))

    message = state["messages"][-1]
    assert message.status == "error"
    assert "non rispondere a memoria" in message.content

def test_the_model_sees_only_the_query_and_the_exclusions():
    parameters = convert_to_openai_tool(tools.find_ticket_categories)["function"]["parameters"]

    assert set(parameters["properties"]) == {"query", "excluded_category_ids"}
    assert parameters["required"] == ["query"]


def test_the_search_results_go_to_the_decision_model_in_their_order(find_graph, fake_decision_model):
    found = [make_category(2, "Certificato di laurea"), make_category(1, "Pagamento tasse")]

    decision, _ = run_find(find_graph, found)

    assert fake_decision_model.received == found
    assert decision == {"action": "PROPOSE", "categories": [
        {"id": 2, "name": "Certificato di laurea", "description": "", "structure_id": 1, "structure_name": ""},
    ]}


def test_the_department_of_the_course_is_told_to_the_decision_model_not_to_the_search(find_graph, fake_decision_model):
    found = [make_category(i, structure_name="DiBEST") for i in range(1, 17)] + [make_category(20, structure_name="CTC")]

    _, client = run_find(find_graph, found, query="certificato di laurea, chimica")

    client.search_ticket_categories.assert_awaited_once_with("certificato di laurea, chimica", excluded_category_ids=None)
    assert fake_decision_model.asked == "certificato di laurea, chimica (CTC)"
    # il suo modulo era il diciassettesimo, dopo l'ultimo posto
    assert 20 in [category.id for category in fake_decision_model.received]


def test_the_excluded_categories_are_passed_to_the_search(find_graph):
    _, client = run_find(find_graph, [make_category(1)], excluded=[7])

    client.search_ticket_categories.assert_awaited_once_with("certificato di laurea", excluded_category_ids=[7])


NOTHING_FOUND = {"action": "ASK", "categories": [], "nothing_found": True}
NO_MATCH = {"action": "NO_MATCH", "categories": []}


def test_the_first_time_nothing_is_found_the_user_is_asked_to_explain_better(find_graph):
    # a "un certificato per l'abbonamento del treno" si rispondeva "non c'è", e gli serviva quello di iscrizione
    result, client = run_find(find_graph, [], history=[HumanMessage("mi serve una cosa")])

    assert result == NOTHING_FOUND
    client.get_ticket_categories.assert_not_called()


def test_the_second_time_nothing_is_found_the_user_is_shown_where_to_ask(find_graph):
    asked = [HumanMessage("mi serve una cosa"), find_message(NOTHING_FOUND), HumanMessage("per l'estero")]

    result, _ = run_find(find_graph, [], history=asked, catalog=[make_category(1), URP])

    assert (result["action"], shown(result), result["general_contact"]) == ("NO_MATCH", [431], True)


def test_who_has_discarded_the_forms_found_is_shown_where_to_ask_at_once(find_graph):
    proposed = [HumanMessage("mi serve una cosa"), decided("PROPOSE", 5), HumanMessage("non è questo")]

    result, _ = run_find(find_graph, [], excluded=[5], history=proposed)

    assert (result["action"], shown(result)) == ("NO_MATCH", [431])


def test_a_new_request_after_a_proposal_is_asked_to_explain_better_first(find_graph):
    proposed = [HumanMessage("mi serve una cosa"), decided("PROPOSE", 5), HumanMessage("poi me ne serve un'altra")]

    result, _ = run_find(find_graph, [], history=proposed)

    assert result == NOTHING_FOUND


@pytest.mark.parametrize("excluded, catalog", [
    ([431], [URP]),  # ha già detto che non gli va bene
    ([5], [make_category(1)]),  # non può aprirlo
    ([5], httpx.ConnectError("giù")),
    ([5], ValueError("risposta che non è JSON")),
])
def test_without_the_general_contact_the_user_is_only_told_that_there_is_no_form(find_graph, excluded, catalog):
    result, _ = run_find(find_graph, [], excluded=excluded, catalog=catalog)

    assert result == NO_MATCH


DIAM = make_category(382, "Richiesta Generica", structure_name="DIAm", url="/tickets/new/diam/richiesta-generica/")
DEMACS_INFO = make_category(346, "Richiesta di informazioni/supporto per studenti", structure_name="DeMaCS",
                            url="/tickets/new/demacs/richiesta-di-informazionisupporto-per-studenti/")


@pytest.mark.parametrize("query, is_employee, excluded, shown_id, told", [
    ("consegnare un documento, DIAm", False, [5], 382, {"department_contact": "DIAm"}),
    ("consegnare un documento, DIAm", True, [5], 382, {"department_contact": "DIAm"}),
    ("un esame non registrato, DeMaCS", False, [5], 346, {"department_contact": "DeMaCS"}),
    # quello del DeMaCS è solo per gli studenti
    ("un esame non registrato, DeMaCS", True, [5], 431, {"general_contact": True}),
    # l'ha già scartato
    ("consegnare un documento, DIAm", False, [382], 431, {"general_contact": True}),
    # il suo dipartimento non ne ha uno, o non si sa qual è
    ("consegnare un documento, DIMES", False, [5], 431, {"general_contact": True}),
    ("consegnare un documento", False, [5], 431, {"general_contact": True}),
    ("consegnare un documento, DIAm o DeMaCS", False, [5], 431, {"general_contact": True}),
])
def test_the_general_form_of_the_department_comes_before_the_one_of_the_urp(
        find_graph, query, is_employee, excluded, shown_id, told):
    result, _ = run_find(find_graph, [], excluded=excluded, query=query, catalog=[URP, DIAM, DEMACS_INFO],
                         is_employee=is_employee)

    assert result | {"categories": []} == NO_MATCH | told
    assert shown(result) == [shown_id]


def test_who_cannot_open_the_general_form_of_the_department_is_shown_the_one_of_the_urp(find_graph):
    result, _ = run_find(find_graph, [], excluded=[5], query="consegnare un documento, DIAm")

    assert shown(result) == [431]


def test_only_the_last_search_before_this_message_says_if_nothing_was_found():
    first, answer, thanks, other = (HumanMessage(text) for text in ("una cosa", "per l'estero", "grazie", "un'altra"))
    nothing, proposed = find_message(NOTHING_FOUND), decided("PROPOSE", 5)

    # quella dello stesso messaggio non conta: l'utente non ha ancora potuto spiegarsi
    assert not conversation.not_found_before([first, nothing])
    assert conversation.not_found_before([first, nothing, answer])
    # un messaggio senza ricerche in mezzo non cambia niente
    assert conversation.not_found_before([first, nothing, answer, AIMessage("Di quale ufficio?"), other])
    # dopo una proposta si riparte da capo
    assert not conversation.not_found_before([first, nothing, answer, proposed, thanks, other])
    # due cose chieste insieme: una trovata e una no
    assert conversation.not_found_before([first, proposed, nothing, answer])
    assert conversation.not_found_before([first, nothing, proposed, answer])


def test_set_field_updates_valid_field_in_opened_form():
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.return_value = FormSchema(
        category_id=10,
        module_id=1,
        fields=[make_field("email")],
    )

    result, _ = run_set_field(
        client, "email", "mario@unical.it", category_id=10
    )

    assert isinstance(result, Command)
    assert result.update["form_fields"] == {"email": "mario@unical.it"}

    tool_message = result.update["messages"][0]
    assert json.loads(tool_message.content) == {
        "ok": True,
        "category_id": 10,
        "field_id": "email",
        "value": "mario@unical.it",
        "message": "Form fields successfully updated.",
    }
    assert tool_message.tool_call_id == "call-set-field"

    client.get_form_schema.assert_awaited_once_with(10)


def test_two_set_field_calls_in_one_message_fill_both_fields():
    # "Arcavacata, Rende": il modello compila comune e provincia con due set_field nello stesso messaggio.
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.return_value = FormSchema(
        category_id=10,
        module_id=1,
        fields=[make_field("comune", label="Comune di nascita", field_type="text"),
                make_field("provincia", label="Provincia di nascita", field_type="text")],
    )
    workflow = StateGraph(FormFillerState, context_schema=ConversationContext)
    workflow.add_node("tools", ToolNode([form_filler.set_field]))
    workflow.add_edge(START, "tools")
    workflow.add_edge("tools", END)
    calls = [
        {"name": "set_field", "args": {"field_id": "comune", "value": "Rende"}, "id": "call-1", "type": "tool_call"},
        {"name": "set_field", "args": {"field_id": "provincia", "value": "Cosenza"}, "id": "call-2",
         "type": "tool_call"},
    ]
    context = ConversationContext(
        uniticket=client,
        user=UserContext(first_name="Ciccio", last_name="Pasticcio", email="ciccio.pasticcio@unical.it",
                         identifier=676767, is_employee=False),
        category_id=10,
    )

    state = asyncio.run(workflow.compile().ainvoke(
        {
            "messages": [AIMessage(content="", tool_calls=calls)],
            "form_fields": {"nome": "Ciccio", "comune": "", "provincia": ""},
        },
        context=context,
    ))

    assert state["form_fields"] == {"nome": "Ciccio", "comune": "Rende", "provincia": "Cosenza"}


def reasons_field() -> FormField:
    choices = ["Motivazioni economiche", "Altro (specifica nella sezione successiva)"]
    return make_field(
        "motivazione_della_rinuncia",
        label="Motivazione della rinuncia",
        field_type="multiple_choice",
        constraints={"choices": [{"value": c, "label": c} for c in choices]},
    )


@pytest.mark.parametrize(
    "value, expected",
    [
        ("Motivazioni economiche", ["Motivazioni economiche"]),
        (
            ["Motivazioni economiche", "Altro (specifica nella sezione successiva)"],
            ["Motivazioni economiche", "Altro (specifica nella sezione successiva)"],
        ),
        (None, None),
    ],
)
def test_set_field_sends_a_list_for_multiple_choice(value, expected):
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.return_value = FormSchema(
        category_id=10, module_id=1, fields=[reasons_field()],
    )

    result, _ = run_set_field(client, "motivazione_della_rinuncia", value)

    assert isinstance(result, Command)
    assert result.update["form_fields"] == {"motivazione_della_rinuncia": expected}
    assert json.loads(result.update["messages"][0].content)["value"] == expected


@pytest.mark.parametrize("value", ["Sono stressato", ["Motivazioni economiche", "Sono stressato"], {"a": 1}, True])
def test_set_field_rejects_multiple_choice_values_outside_the_choices(value):
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.return_value = FormSchema(
        category_id=10, module_id=1, fields=[reasons_field()],
    )

    result, context = run_set_field(client, "motivazione_della_rinuncia", value)

    assert result["ok"] is False
    assert "motivazione_della_rinuncia" in result["error"]



def test_set_field_lists_the_allowed_choices_when_a_value_is_wrong():
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.return_value = FormSchema(
        category_id=10, module_id=1, fields=[reasons_field()],
    )

    result, _ = run_set_field(client, "motivazione_della_rinuncia", "Sono stressato")

    assert result["allowed_values"] == [
        {"value": "Motivazioni economiche", "label": "Motivazioni economiche"},
        {"value": "Altro (specifica nella sezione successiva)", "label": "Altro (specifica nella sezione successiva)"},
    ]


def open_form(*fields):
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.return_value = FormSchema(category_id=10, module_id=1, fields=list(fields))
    return client


def degree_field() -> FormField:
    return make_field(
        "corso",
        label="Corso di laurea",
        field_type="choice",
        constraints={"choices": [{"value": "L-31", "label": "Laurea triennale in Informatica"},
                                 {"value": "LM-18", "label": "Laurea magistrale in Informatica"}]},
    )


def sent_value(result):
    assert isinstance(result, Command), result
    return json.loads(result.update["messages"][0].content)["value"]


def test_set_field_takes_the_value_of_a_choice():
    result, _ = run_set_field(open_form(degree_field()), "corso", "LM-18")

    assert sent_value(result) == "LM-18"


@pytest.mark.parametrize("field_type", ["choice", "multiple_choice"])
@pytest.mark.parametrize("space", ["\u00a0", "\u202f", "  "])
def test_set_field_restores_original_choice_whitespace(field_type, space):
    original = f"- di essere iscritto alla gestione separata{space}INPS"
    value = "- di essere iscritto alla gestione separata INPS"
    field = make_field("dichiara", field_type=field_type,
                       constraints={"choices": [{"value": original, "label": original}]})

    result, _ = run_set_field(open_form(field), "dichiara",
                              [value] if field_type == "multiple_choice" else value)

    expected = [original] if field_type == "multiple_choice" else original
    assert sent_value(result) == expected
    assert result.update["form_fields"] == {"dichiara": expected}


def test_set_field_keeps_exact_choices_and_rejects_ambiguous_whitespace():
    options = ["A\u00a0B", "A\u202fB"]
    field = make_field("dichiara", field_type="choice",
                       constraints={"choices": [{"value": v, "label": v} for v in options]})

    exact, _ = run_set_field(open_form(field), "dichiara", options[0])
    ambiguous, _ = run_set_field(open_form(field), "dichiara", "A B")

    assert sent_value(exact) == options[0]
    assert ambiguous["ok"] is False


@pytest.mark.parametrize("value", ["Laurea magistrale in Informatica", ["LM-18"]])
def test_set_field_rejects_a_label_or_a_list_for_a_choice(value):
    result, _ = run_set_field(open_form(degree_field()), "corso", value)

    assert result["ok"] is False
    assert "corso" in result["error"]


def test_set_field_gives_value_and_label_of_each_choice_when_a_label_is_sent():
    result, _ = run_set_field(open_form(degree_field()), "corso", "Laurea magistrale in Informatica")

    assert result["allowed_values"] == [
        {"value": "L-31", "label": "Laurea triennale in Informatica"},
        {"value": "LM-18", "label": "Laurea magistrale in Informatica"},
    ]


@pytest.mark.parametrize("value, expected", [(True, True), ("true", True), ("False", False), (None, None)])
def test_set_field_sends_true_or_false_for_a_checkbox(value, expected):
    result, _ = run_set_field(open_form(make_field("privacy", field_type="boolean")), "privacy", value)

    assert sent_value(result) == expected


@pytest.mark.parametrize("value", ["sì", 1, ["true"]])
def test_set_field_rejects_anything_else_for_a_checkbox(value):
    result, _ = run_set_field(open_form(make_field("privacy", field_type="boolean")), "privacy", value)

    assert result["ok"] is False
    assert "true o false" in result["error"]


def date_field() -> FormField:
    return make_field("nascita", field_type="date", constraints={"input_formats": ["%d/%m/%Y", "%Y-%m-%d"]})


@pytest.mark.parametrize("value, expected", [("31/12/2002", "2002-12-31"), (" 31/12/2002 ", "2002-12-31"),
                                             ("2002-12-31", "2002-12-31"), ("", "")])
def test_set_field_sends_a_date_of_the_form_as_the_date_input_reads_it(value, expected):
    # Nella pagina il campo è un <input type="date">: prende solo aaaa-mm-gg e scarta il resto.
    result, _ = run_set_field(open_form(date_field()), "nascita", value)

    assert sent_value(result) == expected


def test_set_field_leaves_a_date_as_it_is_when_the_form_does_not_take_the_iso_format():
    field = make_field("nascita", field_type="date", constraints={"input_formats": ["%d/%m/%Y"]})

    result, _ = run_set_field(open_form(field), "nascita", "31/12/2002")

    assert sent_value(result) == "31/12/2002"


def test_set_field_leaves_date_and_time_values_as_they_are():
    # Data e ora sono un campo di testo nella pagina: il formato del modulo va bene così.
    field = make_field("inizio", field_type="datetime", constraints={"input_formats": ["%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M"]})

    result, _ = run_set_field(open_form(field), "inizio", "31/12/2002 09:30")

    assert sent_value(result) == "31/12/2002 09:30"


@pytest.mark.parametrize("value", ["31 dicembre 2002", "12/31/2002", 20021231])
def test_set_field_rejects_a_date_in_another_format_and_shows_the_formats(value):
    result, _ = run_set_field(open_form(date_field()), "nascita", value)

    assert result["ok"] is False
    assert "31/12/2026" in result["error"] and "2026-12-31" in result["error"]



@pytest.mark.parametrize("field_type, value, sent", [
    ("integer", 3, "3"),
    ("integer", " 12 ", "12"),
    ("number", 3.5, "3.5"),
    ("number", "-0.25", "-0.25"),
    ("number", "", ""),
])
def test_set_field_takes_a_number_as_the_browser_reads_it(field_type, value, sent):
    result, _ = run_set_field(open_form(make_field("importo", field_type=field_type)), "importo", value)

    assert sent_value(result) == sent


@pytest.mark.parametrize("field_type, value", [
    ("number", "3,5"),
    ("number", "tre"),
    ("number", True),
    ("number", "1_000"),
    ("integer", "3.5"),
])
def test_set_field_rejects_a_number_the_browser_cannot_read(field_type, value):
    result, _ = run_set_field(open_form(make_field("importo", field_type=field_type)), "importo", value)

    assert result["ok"] is False
    assert "con le cifre" in result["error"]

def test_set_field_does_not_upload_attachments():
    result, _ = run_set_field(open_form(make_field("allegato", field_type="file")), "allegato", "documento.pdf")

    assert result["ok"] is False
    assert "allegato" in result["error"]


def test_set_field_does_not_change_a_value_already_in_the_form():
    result, _ = run_set_field(
        open_form(make_field("email")), "email", "altro@unical.it", state_form_fields={"email": "mario@unical.it"}
    )

    assert result["ok"] is False
    assert result["current_value"] == "mario@unical.it"
    assert "overwrite=true" in result["error"]


def test_set_field_changes_a_value_already_in_the_form_when_the_user_asks():
    result, _ = run_set_field(
        open_form(make_field("email")), "email", "altro@unical.it",
        state_form_fields={"email": "mario@unical.it"}, overwrite=True,
    )

    assert sent_value(result) == "altro@unical.it"
    assert result.update["form_fields"] == {"email": "altro@unical.it"}


@pytest.mark.parametrize("in_form, value", [
    ("", "mario@unical.it"),
    (None, "mario@unical.it"),
    (" mario@unical.it", "mario@unical.it"),
])
def test_set_field_fills_an_empty_field_or_repeats_the_same_value(in_form, value):
    result, _ = run_set_field(open_form(make_field("email")), "email", value, state_form_fields={"email": in_form})

    assert sent_value(result) == value


def test_set_field_compares_choices_as_the_browser_sends_them():
    # Il browser rimanda le caselle spuntate come lista di testi, in qualunque ordine.
    result, _ = run_set_field(
        open_form(reasons_field()), "motivazione_della_rinuncia",
        ["Altro (specifica nella sezione successiva)", "Motivazioni economiche"],
        state_form_fields={"motivazione_della_rinuncia": ["Motivazioni economiche", "Altro (specifica nella sezione successiva)"]},
    )

    assert isinstance(result, Command)


def test_the_form_filler_may_ask_to_overwrite_a_field():
    parameters = convert_to_openai_tool(form_filler.set_field)["function"]["parameters"]

    assert set(parameters["properties"]) == {"field_id", "value", "overwrite"}
    assert parameters["required"] == ["field_id", "value"]


def test_set_field_rejects_field_not_in_opened_form():
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.return_value = FormSchema(
        category_id=10,
        module_id=1,
        fields=[make_field("email")],
    )

    result, context = run_set_field(
        client, "campo_inesistente", "valore", category_id=10
    )

    assert result["ok"] is False
    assert "campo_inesistente" in result["error"]
    assert result["available_fields"][0]["id"] == "email"
    

    client.get_form_schema.assert_awaited_once_with(10)


def test_set_field_rejects_disabled_field():
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.return_value = FormSchema(
        category_id=10,
        module_id=1,
        fields=[
            make_field(
                "matricola",
                label="Matricola",
                field_type="text",
                disabled=True,
            )
        ],
    )

    result, context = run_set_field(
        client, "matricola", "123456", category_id=10
    )

    assert result["ok"] is False
    assert "matricola" in result["error"]
    assert result["available_fields"] == []
    

    client.get_form_schema.assert_awaited_once_with(10)


def test_set_field_returns_error_when_no_form_is_open():
    client = AsyncMock(spec=UniTicketAPI)

    result, _ = run_set_field(
        client, "email", "mario@unical.it", category_id=None
    )

    assert result["ok"] is False
    assert "Nessun form" in result["error"]
    client.get_form_schema.assert_not_called()


def test_set_field_handles_http_error():
    client = AsyncMock(spec=UniTicketAPI)
    client.get_form_schema.side_effect = httpx.ConnectError("offline")

    result, _ = run_set_field(
        client, "email", "mario@unical.it", category_id=10
    )

    assert result["ok"] is False
    assert "comunicazione" in result["error"]
    client.get_form_schema.assert_awaited_once_with(10)


def run_handoff(tool, category_id=10):
    context = ConversationContext(
        uniticket=AsyncMock(spec=UniTicketAPI),
        user=UserContext(
            first_name="Ciccio",
            last_name="Pasticcio",
            email="ciccio.pasticcio@unical.it",
            identifier=676767,
            is_employee=True,
        ),
        category_id=category_id,
    )

    runtime = SimpleNamespace(
        context=context,
        state={
            "messages": [
                AIMessage(content="Pass the conversation to the appropriate agent.")
            ]
        },
        tool_call_id="call-handoff",
    )

    result = asyncio.run(tool.coroutine(runtime))

    return result


def test_form_filling_handoff_updates_current_agent():
    result = run_handoff(tools.form_filling_handoff)

    assert isinstance(result, Command)
    assert result.update["current_agent"] == "form_filler_agent"


def test_form_filling_handoff_does_not_update_agent_without_category():
    result = run_handoff(tools.form_filling_handoff, category_id=None)

    assert result == "Handoff failed: no form has been selected."


def test_triage_handoff_updates_current_agent():
    result = run_handoff(form_filler.triage_handoff)

    assert isinstance(result, Command)
    assert result.update["current_agent"] == "triage_agent"
    # l'ultima cosa che il triage legge gli dice di cercare: con una nota generica chiedeva "cosa ti serve?"
    assert "find_ticket_categories" in result.update["messages"][-1].content


def test_triage_handoff_updates_current_agent_without_category():
    result = run_handoff(form_filler.triage_handoff, category_id=None)

    assert isinstance(result, Command)
    assert result.update["current_agent"] == "triage_agent"


def test_a_handoff_keeps_the_turn_and_drops_the_calls_left_without_a_result():
    def call(name, call_id):
        return {"name": name, "args": {}, "id": call_id, "type": "tool_call"}

    old, question = AIMessage("Ciao", id="a0"), HumanMessage("no, mi serve altro", id="h1")
    wrote = AIMessage("Scrivo il telefono.", id="a1", tool_calls=[call("set_field", "c1")])
    written = ToolMessage("{}", tool_call_id="c1", id="t1")
    last = AIMessage("", id="a2", tool_calls=[call("set_field", "c2"), call("triage_handoff", "c3")])
    runtime = SimpleNamespace(state={"messages": [old, question, wrote, written, last]}, tool_call_id="c3")

    saved = asyncio.run(form_filler.triage_handoff.coroutine(runtime)).update["messages"]

    assert [message.id for message in saved[:3]] == ["a1", "t1", "a2"]
    assert [item["id"] for item in saved[2].tool_calls] == ["c3"]
    assert saved[3].tool_call_id == "c3"
    assert len(last.tool_calls) == 2  # il messaggio dell'agente non si tocca


@pytest.mark.parametrize("tool, other", [(tools.form_filling_handoff, "triage_handoff"),
                                         (form_filler.triage_handoff, "form_filling_handoff")])
def test_a_message_goes_to_the_other_agent_only_once(tool, other):
    def passes(name, call_id):
        return AIMessage("", id=call_id, tool_calls=[{"name": name, "args": {}, "id": call_id, "type": "tool_call"}])

    def hand_off(*messages):
        runtime = SimpleNamespace(state={"messages": list(messages)}, tool_call_id="c2",
                                  context=SimpleNamespace(category_id=7))
        return asyncio.run(tool.coroutine(runtime))

    passed = [HumanMessage("mi serve altro"), passes(other, "c1"), ToolMessage("fatto", tool_call_id="c1")]
    # nello stesso messaggio non torna indietro: il modello legge che deve rispondere lui
    assert hand_off(*passed, passes(tool.name, "c2")) == shared.ANSWER_YOURSELF
    # al messaggio dopo si può di nuovo
    assert isinstance(hand_off(*passed, HumanMessage("anzi, torniamo al modulo"), passes(tool.name, "c2")), Command)


def decided(action, *ids):
    """Un risultato passato di find_ticket_categories, come resta nella conversazione."""
    content = json.dumps({"action": action, "categories": [{"id": category_id} for category_id in ids]})
    return ToolMessage(content=content, name="find_ticket_categories", tool_call_id=f"call-{action}")


def find_message(result):
    return ToolMessage(content=json.dumps(result), name="find_ticket_categories", tool_call_id="call-find")


def department_asked(without_form=None):
    result = {"action": "ASK", "categories": [], "ask_department": True}
    if without_form:
        result["department_without_form"] = without_form
    return find_message(result)


def test_the_conversation_recognizes_the_results_of_the_find_tool():
    assert tools.find_ticket_categories.name == conversation.FIND_TOOL


def test_the_question_about_the_department_is_not_counted_with_the_others():
    messages = [decided("ASK", 1), department_asked()]

    assert conversation.questions_asked(messages) == 1
    assert conversation.department_asked(messages)
    assert not conversation.department_asked(messages, "DiSU")
    assert conversation.department_asked([*messages, department_asked("DiSU")], "DiSU")
    assert not conversation.department_asked([*messages, decided("PROPOSE", 2)])


def test_the_question_asked_when_nothing_was_found_is_not_counted_with_the_others():
    # le categorie che si trovano dopo sono nuove: su quelle non si è ancora chiesto niente
    assert conversation.questions_asked([find_message(NOTHING_FOUND)]) == 0
    assert conversation.questions_asked([find_message(NOTHING_FOUND), decided("ASK", 1)]) == 1


def test_questions_are_counted_for_the_current_request_only():
    assert conversation.questions_asked([decided("ASK", 1), decided("ASK", 2)]) == 2
    assert conversation.questions_asked([decided("ASK", 1), decided("PROPOSE", 2), decided("ASK", 3)]) == 1
    assert conversation.questions_asked([decided("ASK", 1), decided("NO_MATCH")]) == 0


def test_the_log_says_what_was_found_and_decided_without_the_words_of_the_user(find_graph, monkeypatch, caplog):
    class Sure(FirstCandidateModel):
        def estimate(self, query, candidates):
            return Estimate(categories=[(candidates[1], 0.9), (candidates[0], 0.004)], no_match=0.07, needs_info=0.026)

    monkeypatch.setattr(tools, "decision_model", Sure())
    with caplog.at_level("INFO", logger="app"):
        run_find(find_graph, [make_category(1), make_category(2)])

    lines = [record.getMessage() for record in caplog.records if record.name.startswith(("app.decision", "app.tools"))]
    assert lines[0] == "Stima su 2 moduli: 2 0.90, NO_MATCH 0.07, NEEDS_INFO 0.03"
    assert re.fullmatch(r"Ricerca: 2 moduli in \d+\.\d\d s, decisione in \d+\.\d\d s: PROPOSE \[2\]", lines[1])
    assert "certificato" not in caplog.text


def test_finding_stops_asking_when_no_match_stays_the_most_probable(find_graph, monkeypatch):
    class Unlikely(FirstCandidateModel):
        def estimate(self, query, candidates):
            return Estimate(categories=[(candidates[0], 0.3)], no_match=0.7)

    monkeypatch.setattr(tools, "decision_model", Unlikely())
    found = [make_category(1, "Pagamento tasse")]

    first, _ = run_find(find_graph, found)
    second, _ = run_find(find_graph, found, history=[HumanMessage("tasse"), decided("ASK", 1), HumanMessage("sì")])

    assert (first["action"], shown(first)) == ("ASK", [1])
    assert (second["action"], shown(second)) == ("NO_MATCH", [431])


def test_finding_shows_every_version_of_a_form_when_the_model_leaves_one_out(find_graph, monkeypatch):
    class LeavesOneOut(FirstCandidateModel):
        def estimate(self, query, candidates):
            return Estimate(categories=[(candidates[0], 0.5), (candidates[1], 0.4), (candidates[2], 0.1)])

    monkeypatch.setattr(tools, "decision_model", LeavesOneOut())
    found = [make_category(i, f"Riconoscimento esami - {name}", structure_id=i)
             for i, name in enumerate(["DISCAG", "DIMES", "DiCTC"], start=1)]

    decision, _ = run_find(find_graph, found)

    assert [category["id"] for category in decision["categories"]] == [1, 2, 3]


class ByDepartment(FirstCandidateModel):
    """Modello finto: riconosce i certificati; se tra questi c'è quello del dipartimento detto è sicuro, se no è indeciso."""

    times = 0
    none_fits = 0.0

    def estimate(self, query, candidates):
        self.asked, self.times = query, self.times + 1
        forms = [category for category in candidates if "ertificat" in category.name]
        forms = [category for category in forms if f"({category.structure_name})" in query] or forms
        none_fits = self.none_fits if forms else 1
        return Estimate(categories=[(category, (1 - none_fits) / len(forms)) for category in forms], no_match=none_fits)


CERTIFICATES = [make_category(316, "Certificato di Iscrizione", structure_id=1, structure_name="DiBEST"),
                make_category(310, "Certificati di iscrizione e laurea", structure_id=2, structure_name="CTC"),
                make_category(309, "Richiesta certificati - DISU", structure_id=3, structure_name="DiSU"),
                make_category(308, "Richiesta di assegnazione tesi", structure_id=3, structure_name="DiSU")]
HISTORY = {"corso": "LM Scienze Storiche"}
ASK_DEPARTMENT = {"action": "ASK", "categories": [], "ask_department": True}


def shown(result):
    return [category["id"] for category in result["categories"]]


@pytest.fixture
def by_department(monkeypatch):
    model = ByDepartment()
    monkeypatch.setattr(tools, "decision_model", model)
    return model


def test_the_department_is_asked_instead_of_showing_the_forms_of_some(find_graph, by_department):
    result, _ = run_find(find_graph, CERTIFICATES)

    assert result == ASK_DEPARTMENT


def test_who_does_not_say_the_department_sees_the_forms_that_were_found(find_graph, by_department):
    result, _ = run_find(find_graph, CERTIFICATES, history=[department_asked()])

    assert (result["action"], shown(result)) == ("PROPOSE", [316, 310, 309])
    assert "ask_department" not in result


@pytest.mark.parametrize("remembered", [
    HISTORY, {"dipartimento": "Dipartimento di Studi Umanistici"}, {"struttura_di_afferenza": "DiSU"},
])
def test_the_remembered_department_is_used_when_none_is_said(find_graph, by_department, remembered):
    result, _ = run_find(find_graph, CERTIFICATES, remembered=remembered)

    assert (result["action"], shown(result), result["remembered_department"]) == ("PROPOSE", [309], "DiSU")
    assert by_department.asked == "certificato di laurea (DiSU)"


def test_a_small_doubt_does_not_put_aside_the_remembered_department(find_graph, by_department, monkeypatch):
    # come in una chat vera: "ha detto troppo poco" al 9% passava davanti al modulo giusto, e uscivano card a caso
    first = Estimate(categories=list(zip(CERTIFICATES, [0.62, 0.15, 0.1])), needs_info=0.13)
    with_department = by_department.estimate
    monkeypatch.setattr(by_department, "estimate", lambda query, found: with_department(query, found) if "DiSU" in query else first)

    result, _ = run_find(find_graph, CERTIFICATES, remembered=HISTORY)

    assert (result["action"], shown(result), result["remembered_department"]) == ("PROPOSE", [309], "DiSU")


def test_the_department_in_the_request_wins_over_the_remembered_one(find_graph, by_department):
    result, _ = run_find(find_graph, CERTIFICATES, query="certificato di laurea, chimica", remembered=HISTORY)

    assert shown(result) == [310]
    assert "remembered_department" not in result


def test_the_department_is_asked_when_the_remembered_data_do_not_agree(find_graph, by_department):
    remembered = HISTORY | {"dipartimento": "Dipartimento di Matematica e Informatica"}

    result, _ = run_find(find_graph, CERTIFICATES, remembered=remembered)

    assert result == ASK_DEPARTMENT


@pytest.mark.parametrize("options, department", [
    ({"query": "certificato di laurea, giurisprudenza", "remembered": HISTORY}, "DiScAG"),
    ({"remembered": {"corso": "Giurisprudenza"}}, "DiScAG"),
    # "ce ne sono altri?": quello del suo dipartimento l'ha già visto
    ({"remembered": HISTORY, "excluded": [309]}, "DiSU"),
])
def test_the_user_is_told_once_that_the_department_has_no_form(find_graph, by_department, options, department):
    found = [category for category in CERTIFICATES if category.id not in options.get("excluded", [])]
    told = ASK_DEPARTMENT | {"department_without_form": department}

    first, _ = run_find(find_graph, found, history=[department_asked()], **options)
    again, _ = run_find(find_graph, found, history=[department_asked(department)], **options)

    # se gli serve proprio per il suo dipartimento, può chiedere all'URP
    assert shown(first) == [431]
    assert first | {"categories": []} == told | {"general_contact": True}
    # dopo si vedono i moduli degli altri; se il dipartimento è scritto nella richiesta, con la card dell'URP in fondo
    others = [id for id in (316, 310, 309) if id not in options.get("excluded", [])]
    assert (again["action"], shown(again)) == ("PROPOSE", [*others, 431] if "query" in options else others)


@pytest.mark.parametrize("found, none_fits", [(CERTIFICATES, 0.25), (CERTIFICATES[:1], 0)])
def test_with_the_forms_of_the_others_the_model_is_told_that_the_department_has_none(find_graph, by_department, found, none_fits):
    by_department.none_fits = none_fits  # il dubbio che nessuno vada bene, oppure un modulo solo

    result, _ = run_find(find_graph, found, query="certificato di laurea, giurisprudenza")

    assert (result["action"], result["department_without_form"]) == ("PROPOSE", "DiScAG")
    assert (shown(result), result["general_contact"]) == ([*(c.id for c in found if "ertificat" in c.name), 431], True)
    assert "ask_department" not in result


def test_after_the_forms_of_the_others_comes_the_general_one_of_the_department(find_graph, by_department):
    result, _ = run_find(find_graph, CERTIFICATES, query="certificato di laurea, ingegneria dell'ambiente", catalog=[URP, DIAM])

    assert (shown(result)[-1], result["department_contact"]) == (382, "DIAm")
    assert result["department_without_form"] == "DIAm" and "general_contact" not in result


def test_another_form_of_the_department_is_not_shown_for_the_one_it_lacks(find_graph, by_department):
    badge = make_category(302, "Richiesta Badge", structure_id=4, structure_name="DiCES")

    result, _ = run_find(find_graph, [*CERTIFICATES, badge], query="certificato di laurea, scienze dell'educazione")

    assert result | {"categories": []} == ASK_DEPARTMENT | {"department_without_form": "DiCES", "general_contact": True}
    assert shown(result) == [431]
    # una volta con tutti i moduli e una con quelli che può usare, non di più: ogni volta si paga
    assert by_department.times == 2


def test_who_names_two_departments_is_not_asked_which_one(find_graph, by_department):
    query = "certificato, passo da economia a giurisprudenza"

    result, _ = run_find(find_graph, CERTIFICATES, query=query)

    assert (result["action"], shown(result)) == ("PROPOSE", [316, 310, 309])
    assert "department_without_form" not in result
    assert by_department.asked == query


def test_the_memory_does_not_change_a_service_of_a_common_office(find_graph, by_department):
    office = make_category(5, "Certificato per uso estero", structure_id=8, structure_name="Servizi Didattici")

    result, _ = run_find(find_graph, [office, *CERTIFICATES], query="certificato per l'estero", remembered=HISTORY)

    assert shown(result) == [5, 316, 310, 309]
    assert by_department.asked == "certificato per l'estero"


def test_set_field_uses_the_schema_already_read_in_the_turn():
    """Lo schema che il grafo ha messo nello state basta: uniTicket non viene richiamato per ogni campo."""
    client = Mock(spec=UniTicketAPI)
    client.get_form_schema = AsyncMock()
    schema = FormSchema(category_id=10, module_id=3, fields=[make_field("email_field")]).model_dump(exclude_unset=True)

    result, _ = run_set_field(client, "email_field", "ada@unical.it", state_schema=schema)

    assert get_set_field_result(result.update)["ok"] is True
    client.get_form_schema.assert_not_awaited()


def test_set_field_reads_the_schema_again_when_the_state_has_another_form():
    client = Mock(spec=UniTicketAPI)
    client.get_form_schema = AsyncMock(return_value=FormSchema(category_id=10, module_id=3,
                                                                fields=[make_field("email_field")]))
    other = FormSchema(category_id=99, module_id=1, fields=[]).model_dump(exclude_unset=True)

    result, _ = run_set_field(client, "email_field", "ada@unical.it", state_schema=other)

    assert get_set_field_result(result.update)["ok"] is True
    client.get_form_schema.assert_awaited_once_with(10)


def test_set_field_warns_when_a_fiscal_code_is_not_valid():
    """Il valore resta nel campo, ma il modello sa che non è valido e lo dice all'utente."""
    client = Mock(spec=UniTicketAPI)
    field = make_field("codice_fiscale", label="Codice Fiscale", field_type="text")
    schema = FormSchema(category_id=10, module_id=3, fields=[field]).model_dump(exclude_unset=True)

    wrong, _ = run_set_field(client, "codice_fiscale", "FFRASDLASK123VV", state_schema=schema)
    right, _ = run_set_field(client, "codice_fiscale", "RSSMRA02B14D086U", state_schema=schema)

    assert wrong.update["form_fields"] == {"codice_fiscale": "FFRASDLASK123VV"}
    assert "non è un codice fiscale valido" in get_set_field_result(wrong.update)["warning"]
    assert "warning" not in get_set_field_result(right.update)
