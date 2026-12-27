import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.ag_ui.agent import browser_result
from app.ag_ui.mapper import map_conversation_context
from app.client.api import UniTicketAPI
from app.client.context import ConversationContext, MemoryContext, UserContext
from app.guardrail.output import own_data
from app.tools import form_filler
from app.tools.form_filler import remember, set_memory

ON = MemoryContext(enabled=True, asked=True, values={"corso": "Informatica"})


def runtime(memory=None, messages=()):
    user = UserContext(first_name="Mario", last_name="Rossi", email="mario@unical.it", identifier=None,
                       is_employee=False, memory=memory)
    context = ConversationContext(uniticket=Mock(spec=UniTicketAPI), user=user)
    return SimpleNamespace(context=context, state={"messages": list(messages)}, tool_call_id="call-1")


def run(tool, runtime_, **args):
    return asyncio.run(tool.coroutine(runtime=runtime_, **args))


def test_the_memory_arrives_with_the_user_and_a_broken_one_counts_as_off():
    user = map_conversation_context({"user": {"memory": {"enabled": True, "asked": True,
                                                         "values": {"cellulare": "3471234567"}}}})["user"]
    assert user.memory == MemoryContext(enabled=True, asked=True, values={"cellulare": "3471234567"})
    assert "carriera_precedente" in user.as_context()
    for broken in (None, "acceso", {"enabled": "forse"}, {"values": {"cellulare": 3}}):
        assert map_conversation_context({"user": {"memory": broken}})["user"].memory is None


@pytest.mark.parametrize("answer", ["Sì, ricordali", "si", "Ok", "va bene, ricorda pure", "Yes please"])
def test_memory_is_turned_on_only_after_a_yes(answer):
    assert run(set_memory, runtime(messages=[HumanMessage(answer)]), enabled=True) == {"ok": True, "enabled": True}


@pytest.mark.parametrize("answer", ["No, grazie", "il mio cellulare è 3471234567", "non so"])
def test_without_a_yes_memory_stays_off(answer):
    result = run(set_memory, runtime(messages=[HumanMessage(answer)]), enabled=True)
    assert result["ok"] is False
    # spegnerla si può sempre
    assert run(set_memory, runtime(messages=[HumanMessage(answer)]), enabled=False) == {"ok": True, "enabled": False}


def test_nothing_is_remembered_while_memory_is_off():
    result = run(remember, runtime(MemoryContext(asked=True)), key="cellulare", value="3471234567")
    assert result["ok"] is False


def test_with_memory_on_a_value_is_remembered_cleaned_up():
    result = run(remember, runtime(ON), key="indirizzo", value="  Via Popilia 12,\n Cosenza ")
    assert result == {"ok": True, "key": "indirizzo", "value": "Via Popilia 12, Cosenza"}


@pytest.mark.parametrize("said, kept", [
    # dal modello vero: la via è un segnaposto, e una volta ha ricopiato solo quello che leggeva
    ("Cosenza, 87036, numero 14", "Contrada Vigne Vecchie, Cosenza, 87036, numero 14"),
    ("Contrada Vigne Vecchie", "Contrada Vigne Vecchie, Cosenza, 87036, numero 14"),
    ("Cosenza (CS), CAP 87036", "Contrada Vigne Vecchie, Cosenza, 87036, numero 14"),  # dal vivo: "CAP" non è un altro indirizzo
    ("contrada Vigne Vecchie n. 14, 87036 Cosenza", "Contrada Vigne Vecchie, Cosenza, 87036, numero 14"),
    # un altro indirizzo, o uno che dice di più, resta quello dell'utente
    ("numero 14, Contrada Vigne Vecchie, 87036 Cosenza", "numero 14, Contrada Vigne Vecchie, 87036 Cosenza"),  # c'è tutto
    ("Via Roma 5, Cosenza", "Via Roma 5, Cosenza"), ("Contrada Vigne Vecchie 14, Rende", "Contrada Vigne Vecchie 14, Rende"),
])
def test_the_address_of_the_form_is_remembered_with_all_its_parts(said, kept):
    labels = {"residente_in": "Residente in", "provincia": "Provincia di residenza", "cap": "CAP", "via": "Via e numero civico"}
    fields = {"residente_in": "Contrada Vigne Vecchie", "provincia": "Cosenza", "cap": "87036", "via": "numero 14"}
    where = runtime(ON)
    where.state |= {"form_schema": {"fields": [{"id": item, "label": label} for item, label in labels.items()]}, "form_fields": fields}
    assert run(remember, where, key="indirizzo", value=said)["value"] == kept
    # gli altri campi non sono ancora scritti: vale quello che c'è
    where.state["form_fields"] = {"residente_in": "Contrada Vigne Vecchie"}
    assert run(remember, where, key="indirizzo", value=said)["value"] == said


def test_after_a_yes_in_this_turn_the_data_can_be_remembered_at_once():
    turned_on = ToolMessage(json.dumps({"ok": True, "enabled": True}), tool_call_id="c0", name="set_memory")
    messages = [HumanMessage("Sì, ricordali"), AIMessage("", tool_calls=[{"name": "set_memory", "args": {}, "id": "c0"}]),
                turned_on]
    assert run(remember, runtime(MemoryContext(asked=True), messages), key="corso", value="Informatica")["ok"] is True
    # un sì di un turno precedente non vale per questo: la memoria l'ha già accesa il widget, o no
    later = [*messages, AIMessage("Fatto"), HumanMessage("il mio cellulare è 333")]
    assert run(remember, runtime(MemoryContext(asked=True), later), key="cellulare", value="333")["ok"] is False


def test_set_memory_and_remember_in_the_same_step_after_a_yes():
    # il modello li chiama insieme: quando remember gira, set_memory non ha ancora un risultato
    both = AIMessage("", tool_calls=[{"name": "set_memory", "args": {"enabled": True}, "id": "c0"},
                                     {"name": "remember", "args": {"key": "cellulare", "value": "347"}, "id": "c1"}])
    off = MemoryContext(asked=True)
    assert run(remember, runtime(off, [HumanMessage("Sì, ricordali"), both]), key="cellulare", value="347")["ok"] is True
    # senza un sì dell'utente la chiamata non basta
    assert run(remember, runtime(off, [HumanMessage("il numero è 347"), both]), key="cellulare",
               value="347")["ok"] is False


def test_only_the_expected_keys_can_be_remembered():
    schema = remember.tool_call_schema.model_json_schema()
    assert schema["properties"]["key"]["enum"] == list(form_filler.MEMORY_KEYS)


def test_the_widget_gets_the_memory_results_and_only_ok_or_not_ok():
    assert browser_result("remember", '{"ok": true, "key": "corso", "value": "Informatica"}') == (
        '{"ok": true, "key": "corso", "value": "Informatica"}')
    assert browser_result("remember", '{"ok": false, "error": "spenta"}') == '{"ok": false}'
    assert browser_result("set_memory", '{"ok": true, "enabled": true}') == '{"ok": true, "enabled": true}'


def test_remembered_values_count_as_the_users_own_data_for_the_answer_guard():
    user = UserContext(first_name="Mario", last_name="Rossi", email="m@unical.it", identifier=None, is_employee=False,
                       memory=MemoryContext(enabled=True, asked=True, values={"indirizzo": "Via Popilia 12"}))
    assert {"via", "popilia", "12"} <= own_data(user)


def test_an_invalid_fiscal_code_is_not_remembered_and_the_model_is_told():
    # come nel test dal vivo: 15 caratteri, formato sbagliato
    result = run(remember, runtime(ON), key="codice_fiscale", value="FFRASDLASK123VV")
    assert result["ok"] is False
    assert "non è un codice fiscale valido" in result["error"]
    good = run(remember, runtime(ON), key="codice_fiscale", value="rssmra02b14 d086u")
    assert good == {"ok": True, "key": "codice_fiscale", "value": "RSSMRA02B14D086U"}
