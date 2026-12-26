"""I dati personali di chiunque si riconoscono dalla forma; gli altri numeri restano leggibili."""

import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.client.context import UserContext
from app.guardrail.node import make_guardrail_node
from app.guardrail.rules import Verdict
from app.privacy import PersonalData
from test_privacy import ADA, Model, run


def user(**more):
    return UserContext(**{"first_name": "Marta", "last_name": "Greco", "email": "marta.greco@studenti.unical.it",
                          "identifier": None, "is_employee": False, **more})


@pytest.mark.parametrize("text, hidden, real", [
    ("il mio IBAN è IT60 X054 2811 1010 0000 0123 456.", "il mio IBAN è {{IBAN}}.", "IT60X0542811101000000123456"),
    ("iban it60x0542811101000000123457", "iban {{IBAN}}", "IT60X0542811101000000123457"),  # scritto male, ma è il suo
    ("DE89 3704 0044 0532 0130 00", "{{IBAN}}", "DE89370400440532013000"),
    ("mia madre, CF rssnna70a41d086x,", "mia madre, CF {{CODICE_FISCALE}},", "RSSNNA70A41D086X"),
    ("PEC: m.rossi+tesi@pec.example.it.", "PEC: {{EMAIL_2}}.", "m.rossi+tesi@pec.example.it"),
    ("carta n. CA12345AB", "carta n. {{NUMERO_DOCUMENTO}}", "CA12345AB"),
    ("carta AV 1234567, comune", "carta {{NUMERO_DOCUMENTO}}, comune", "AV1234567"),
    ("passaporto YA1234567", "passaporto {{NUMERO_DOCUMENTO}}", "YA1234567"),
    ("matricola n. 231046", "matricola n. {{MATRICOLA}}", "231046"),
    ("La mia matricola è: 231046", "La mia matricola è: {{MATRICOLA}}", "231046"),
    ("Matr. 9012", "Matr. {{MATRICOLA}}", "9012"),
    ("tel. 347 1234567", "tel. {{TELEFONO}}", "3471234567"),
    ("+39 347.123.4567", "{{TELEFONO}}", "3471234567"),
    ("0039-3471234567", "{{TELEFONO}}", "3471234567"),
    ("347/12 34 567", "{{TELEFONO}}", "3471234567"),
    ("casa 0984 493456, grazie", "casa {{TELEFONO}}, grazie", "0984493456"),
    ("+44 20 7946 0958", "{{TELEFONO}}", "+442079460958"),
])
def test_what_is_recognized_and_the_value_that_comes_back(text, hidden, real):
    someone = user()
    assert PersonalData(someone).hide(text) == hidden
    placeholder = hidden[hidden.index("{{"):hidden.index("}}") + 2]
    assert PersonalData(someone).show(placeholder) == real


@pytest.mark.parametrize("text", [
    "il 14/09/2026 dalle 09:30 alle 12:15, a.a. 2026/2027", "protocollo n. 0012345 del 05.12.2026", "ISEE 12.345,67 euro",
    "importo 3471234,56 e 3.471.234.567", "87036 Rende (CS)", "codice 27006169, 12 CFU, voto 30", "2026-09-14T10:00:00",
    "richiesta c8a496b9a39a4e6786051a89c91d7aba", "https://www.unical.it/tickets/3471234567/", "matricola del corso 2026",
    "la matricola non la ricordo, ho 25 anni", "IT Service 2026 all'ufficio", "aula MT 12, cubo 31B", "3 esami, 100 euro, 2026",
])
def test_other_numbers_stay_readable(text):
    assert PersonalData(user()).hide(text) == text


def test_more_values_of_the_same_kind_have_their_own_placeholder():
    someone = user()
    text = PersonalData(someone).hide("tel. 347 1234567 o 333 1112223; mio padre 3331112223, a@b.it")
    assert text == "tel. {{TELEFONO}} o {{TELEFONO_2}}; mio padre {{TELEFONO_2}}, {{EMAIL_2}}"
    # chi rimette i valori è un'altra istanza, della stessa richiesta
    assert PersonalData(someone).show("{{TELEFONO_2}} {{telefono}} {{EMAIL}}") == (
        "3331112223 3471234567 marta.greco@studenti.unical.it")
    assert PersonalData(user()).show("{{TELEFONO}}") == "{{TELEFONO}}"  # un'altra richiesta non li conosce


def test_the_users_own_data_written_in_another_way_keep_their_placeholder():
    assert PersonalData(ADA).hide("347 1234567, 347.123.4567 e +393471234567") == (
        "{{CELLULARE}}, {{CELLULARE}} e {{CELLULARE}}")


def test_the_contacts_of_an_office_stay_readable_and_the_ones_in_a_sent_request_do_not():
    contact = "Scrivi a ufficio@unical.it o chiama lo 0984 493456"
    sent = PersonalData(user()).hide_messages([
        SystemMessage(contact), ToolMessage(contact, tool_call_id="1", name="search_unical_web"), AIMessage(contact),
        ToolMessage(contact, tool_call_id="2", name="get_my_ticket"), AIMessage(contact)])
    hidden = "Scrivi a {{EMAIL_2}} o chiama lo {{TELEFONO}}"
    assert [message.text for message in sent] == [contact, contact, contact, hidden, hidden]


def test_the_free_fields_of_the_form_too():
    fields = {"note": "chiamatemi al 347 1234567", "pec": "m.rossi@pec.it", "crediti": 12, "voto": "30"}
    assert PersonalData(user()).hide_values(fields) == {
        "note": "chiamatemi al {{TELEFONO}}", "pec": "{{EMAIL_2}}", "crediti": 12, "voto": "30"}


def test_the_form_gets_the_number_of_the_chat_and_of_the_document_and_the_model_does_not(monkeypatch):
    model = Model(AIMessage("", tool_calls=[
        {"name": "set_field", "args": {"field_id": "telefono", "value": "{{TELEFONO_2}}"}, "id": "1"},
        {"name": "set_field", "args": {"field_id": "motivo", "value": "Rimborso su {{IBAN}}, padre {{TELEFONO}}"}, "id": "2"},
    ]), AIMessage("Ho scritto {{TELEFONO_2}}. Il resto?"))
    # la numerazione comincia dalla chat, che il controllo dei messaggi legge per prima
    state = run(monkeypatch, model, [HumanMessage("rimborso su IT60X0542811101000000123456, mio padre ha il 333 1112223")],
                document={"name": "domanda.pdf", "text": "Marta Greco, tel. 320 9998887"})
    assert state["form_fields"] == {"telefono": "3209998887",
                                    "motivo": "Rimborso su IT60X0542811101000000123456, padre 3331112223"}
    assert state["messages"][-1].text == "Ho scritto 3209998887. Il resto?"
    for received in model.received:
        text = str([(m.content, getattr(m, "tool_calls", "")) for m in received])
        for private in ("9998887", "1112223", "IT60X"):
            assert private not in text, private


def test_a_student_number_written_in_a_field_is_hidden_like_in_the_chat():
    call = {"name": "set_field", "args": {"field_id": "per_chi", "value": "231046"}, "id": "1"}
    sent = PersonalData(user(identifier=204433)).hide_messages([
        HumanMessage("per la matricola 231046, 12 esami"), AIMessage("", tool_calls=[call]),
        ToolMessage('{"ok": true, "field_id": "per_chi", "value": "231046"}', tool_call_id="1", name="set_field"),
        AIMessage("Ho scritto la matricola (231046, non la tua).")])
    assert sent[1].tool_calls[0]["args"]["value"] == "{{MATRICOLA_2}}" and "231046" not in str(sent)


def test_jev_does_not_receive_them(monkeypatch):
    read = []
    monkeypatch.setattr("app.guardrail.node.judge", lambda _model, text, *_args, **_kwargs: read.append(text) or Verdict.ALLOWED)
    state = {"messages": [HumanMessage("tel. 347 1234567")], "form_fields": {"note": "IBAN IT60X0542811101000000123456 ok"},
             "document": {"name": "a.pdf", "text": "CF RSSNNA70A41D086X"}}
    asyncio.run(make_guardrail_node(object())(state, SimpleNamespace(context=SimpleNamespace(user=user()))))
    assert read == ["tel. {{TELEFONO}}", "{'note': 'IBAN {{IBAN}} ok'}", "CF {{CODICE_FISCALE}}"]
