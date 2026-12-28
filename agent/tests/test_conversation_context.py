import asyncio
import json
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import HumanMessage
from pydantic import ValidationError

from app import graph
from app.client.api import UniTicketAPI
from app.client.context import ConversationContext, MemoryContext, TaxpayerData, UserContext


def test_conversation_context_is_frozen():
    user = UserContext(first_name="Ada", last_name="Rossi", email="ada@example.com",
                       identifier=1, is_employee=False)
    context = ConversationContext(uniticket=Mock(spec=UniTicketAPI), user=user,
                                  category_id=12)
    with pytest.raises(ValidationError):
        context.category_id = 99
    with pytest.raises(ValidationError):
        context.user = user


def test_conversation_context_schema_excludes_runtime_client_and_form_fields():
    schema = ConversationContext.model_json_schema()
    assert "uniticket" not in schema["properties"]
    assert "uniticket" not in schema.get("required", [])
    assert "form_fields" not in schema["properties"]
    assert {"user", "category_id"} <= schema["properties"].keys()

def whole_user():
    return UserContext(
        first_name="Ada", last_name="Rossi", email="ada@example.com", identifier=676767, is_employee=False,
        taxpayer_data=TaxpayerData(taxpayer_id="RSSDAA00A41D086X", date="2000-01-01", gender="female", province="CS",
                                   city="Cosenza", country="Italia"),
        memory=MemoryContext(enabled=True, asked=True, values={
            "corso": "Informatica", "dipartimento": "DeMaCS", "struttura_di_afferenza": "Biblioteca",
            "qualifica": "tecnico", "cellulare": "3471234567", "indirizzo": "via Roma 1",
            "email_personale": "ada@casa.it", "codice_fiscale": "RSSDAA00A41D086X", "matricola": "676767",
            "data_di_nascita": "01/01/2000", "luogo_di_nascita": "Cosenza", "carriera_precedente": "Lettere, Bari"}))


def messages_for(monkeypatch, node, category_id):
    """Il messaggio di sistema che riceve l'agente `node` quando scrive Ada."""
    agent = AsyncMock()
    agent.ainvoke.side_effect = lambda state, context: {"messages": state["messages"]}
    monkeypatch.setattr(graph, node, lambda *_: agent)
    monkeypatch.setattr(graph.get_form_schema, "coroutine", AsyncMock(return_value={"name": "Badge", "fields": []}))
    asyncio.run(graph.create_graph().ainvoke(
        {"messages": [HumanMessage("mi serve un certificato")]},
        context=ConversationContext(uniticket=AsyncMock(spec=UniTicketAPI), user=whole_user(), category_id=category_id)))
    return agent.ainvoke.call_args.args[0]["messages"][0].text


def test_the_search_agent_does_not_receive_who_the_user_is(monkeypatch):
    text = messages_for(monkeypatch, "create_triage_graph", None)
    for private in ("Ada", "Rossi", "ada@", "676767", "RSSDAA00A41D086X", "2000", "Cosenza", "3471234567", "via Roma",
                    "Bari"):
        assert private not in text, private


def test_the_search_agent_still_knows_what_helps_to_find_a_form(monkeypatch):
    text = messages_for(monkeypatch, "create_triage_graph", None)
    for useful in ('"is_employee": false', "Informatica", "DeMaCS", "Biblioteca", "tecnico"):
        assert useful in text, useful


def test_the_form_filler_receives_placeholders_for_the_whole_profile(monkeypatch):
    text = messages_for(monkeypatch, "create_form_filler_agent", 7)
    for needed in ("{{NOME}}", "{{COGNOME}}", "{{EMAIL}}", "{{MATRICOLA}}", "{{CODICE_FISCALE}}", "{{CELLULARE}}"):
        assert needed in text, needed
    for private in ("Ada", "ada@", "676767", "RSSDAA00A41D086X", "3471234567"):
        assert private not in text, private


@pytest.mark.parametrize("remembered, useful, departments", [
    ({"corso": "LM Scienze Storiche", "dipartimento": "Dipartimento di Studi Umanistici"}, {"corso", "dipartimento"}, ["DiSU"]),
    ({"struttura_di_afferenza": "Biblioteca", "qualifica": "tecnico"}, {"struttura_di_afferenza", "qualifica"}, []),
    # non si sa quale dei due vale: il modello non li vede, così il dipartimento si chiede
    ({"corso": "LM Scienze Storiche", "dipartimento": "Dipartimento di Matematica e Informatica", "qualifica": "tutor"},
     {"qualifica"}, ["DiSU", "DeMaCS"]),
])
def test_remembered_data_that_do_not_agree_are_not_used_to_search(remembered, useful, departments):
    user = UserContext(first_name="Ada", last_name="Rossi", email="ada@example.com", identifier=None, is_employee=False,
                       memory=MemoryContext(enabled=True, values=remembered))

    assert set(json.loads(user.for_search())["memory"]) == useful
    assert user.departments == departments


def test_the_search_agent_is_told_the_department_of_the_remembered_course():
    # con il solo corso il modello ha scritto "Ingegneria Informatica (DeMaCS)": lì c'è "Artificial Intelligence and..."
    course = "LM INGEGNERIA INFORMATICA (CYBERSECURITY - ARTIFICIAL INTELLIGENCE E MACHINE LEARNING)"
    user = UserContext(first_name="Ada", last_name="Rossi", email="ada@example.com", identifier=None, is_employee=False,
                       memory=MemoryContext(enabled=True, values={"corso": course}))

    assert json.loads(user.for_search())["memory"] == {"corso": course, "dipartimento": "DIMES"}


def test_without_a_memory_the_search_context_is_still_valid():
    user = UserContext(first_name="Ada", last_name="Rossi", email="ada@example.com", identifier=None, is_employee=True)
    assert json.loads(user.for_search()) == {"is_employee": True, "memory": {}}
