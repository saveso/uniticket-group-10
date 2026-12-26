"""Allegare al modulo il documento dato in chat: solo in un campo allegato, e il file lo mette il widget."""

import asyncio
import json

import pytest
from types import SimpleNamespace

from ag_ui.core import EventType, ToolCallResultEvent
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from app.ag_ui.agent import NOT_APPLIED, SHOWN_RESULTS, for_browser
from app.forms.progress import document_note, form_progress, status_text
from app.tools import form_filler

CONTRACT = {"name": "contratto.pdf", "text": "Titolare: prof. Aldo Ferri."}
SCHEMA = {"fields": [
    {"id": "titolare", "label": "Titolare", "type": "text", "required": True, "constraints": {}},
    {"id": "contratto", "label": "Contratto in essere", "type": "file", "required": True, "constraints": {}},
    {"id": "viaggi", "label": "Viaggi", "type": "array", "required": True, "constraints": {}},
]}


FIRST = [HumanMessage("Ti ho allegato un documento: compila il modulo con quello che trovi lì.")]


def attach(field_id, document=CONTRACT, schema=SCHEMA, messages=FIRST):
    runtime = SimpleNamespace(state={"document": document, "form_schema": schema, "form_fields": {},
                                     "messages": messages}, tool_call_id="call-attach",
                              context=SimpleNamespace(category_id=10))
    return asyncio.run(form_filler.attach_document.coroutine(field_id, runtime))


def test_the_document_goes_to_an_attachment_field_and_counts_as_given_until_the_widget_answers():
    result = attach("contratto")

    assert isinstance(result, Command)
    assert result.update["form_fields"] == {"contratto": "contratto.pdf"}
    assert json.loads(result.update["messages"][0].content) == {
        "ok": True, "category_id": 10, "field_id": "contratto", "name": "contratto.pdf"}


def test_only_an_attachment_field_of_the_open_form_can_take_the_document():
    for field_id in ("titolare", "viaggi", "inventato"):
        result = attach(field_id)

        assert result["ok"] is False
        assert result["attachment_fields"] == [{"id": "contratto", "label": "Contratto in essere"}]


def test_without_a_document_there_is_nothing_to_attach():
    result = attach("contratto", document=None)

    assert result["ok"] is False
    assert "documento" in result["error"]


def test_the_assistant_is_told_it_may_attach_the_document_only_when_there_is_an_attachment_field():
    with_field = status_text(form_progress(SCHEMA, {}), {}, document="contratto.pdf")
    without_document = status_text(form_progress(SCHEMA, {}), {})
    no_field = status_text(form_progress({"fields": SCHEMA["fields"][:1]}, {}), {}, document="contratto.pdf")

    assert "«contratto.pdf»" in with_field
    # chiaramente il file richiesto: subito, dicendolo; nel dubbio si chiede; se lo chiede l'utente, anche un altro file
    assert "attach it now, without asking, and say so in your answer, naming the field" in with_field
    assert "If you are not sure that it is the right file, ask the user" in with_field
    assert "If the user asks you to attach it, do it" in with_field
    assert "do not attach it" in with_field
    assert "never in this chat" not in with_field
    assert "attach_document" not in without_document
    assert "attach_document" not in no_field


def test_the_widget_gets_the_result_and_a_refusal_only_as_not_applied():
    names = {"call-ok": "attach_document", "call-no": "attach_document"}
    ok = '{"ok": true, "field_id": "contratto", "name": "c.pdf"}'

    def event(call, content):
        return ToolCallResultEvent(type=EventType.TOOL_CALL_RESULT, message_id="m", tool_call_id=call, content=content)

    assert "attach_document" in SHOWN_RESULTS
    assert for_browser(event("call-ok", ok), names).content == ok
    assert for_browser(event("call-no", '{"ok": false, "error": "Non è un campo allegato"}'), names).content == NOT_APPLIED


PROPOSAL = AIMessage("Il documento sembra il contratto: vuoi che lo alleghi nel campo «Contratto in essere»?")


@pytest.mark.parametrize("messages", [
    FIRST,  # chiaramente il file richiesto: si allega subito, senza un sì
    [*FIRST, PROPOSAL, HumanMessage("sì")],
    [*FIRST, PROPOSAL, HumanMessage("Si, allegalo pure.")],
    [*FIRST, AIMessage("Ho compilato il titolare. Hai altri contratti?"), HumanMessage("no")],
    [HumanMessage("Non ho allegato niente prima, ecco il contratto: allegalo")],
    [HumanMessage("il documento si trova in allegato")],
], ids=["first message", "yes", "yes and asks", "no to another question", "non ho allegato", "in allegato"])
def test_the_document_can_be_attached_without_a_yes(messages):
    assert isinstance(attach("contratto", messages=messages), Command)


@pytest.mark.parametrize("last", [
    "no", "No grazie.", "non allegarlo", "Non lo allegare, compila e basta", "lo allego io dalla pagina",
    "lo aggiungo io", "io lo carico dopo", "please don't attach it", "I'll add it myself",
])
def test_a_no_from_the_user_is_respected_whatever_the_model_does(last):
    result = attach("contratto", messages=[*FIRST, PROPOSAL, HumanMessage(last)])

    assert result["ok"] is False and "non allegarlo" in result["error"]


def test_the_assistant_is_told_when_the_users_name_is_not_in_the_document():
    maria = {"name": "carta.jpg", "text": "CARTA D'IDENTITA\nCognome: ROSSI\nNome: MARIA\nNata a ROMA"}
    mine = {"name": "esami.jpg", "text": "Studente: ROSSÌ MÀRIO\nStoria medievale 12 CFU"}

    note = document_note(maria, "Mario", "Rossi")
    assert "The user's name is not in the document «carta.jpg»" in note
    assert "Mario" not in note and "Rossi" not in note
    assert "say it once" in note and "If it names nobody, say nothing about it." in note
    # il nome c'è anche in maiuscolo e con gli accenti: niente nota
    assert document_note(mine, "Mario", "Rossi") == ""
    assert document_note(None, "Mario", "Rossi") == ""
    # senza il nome dell'utente non si può controllare
    assert document_note(maria, "", "") == ""


@pytest.mark.parametrize("text, first, last, is_mine", [
    ("Titolare: Anna D\u2019Agostino", "Anna", "D'Agostino", True),  # l'apostrofo curvo di Word
    ("Titolare: Maria Greco", "Maria Rosaria", "Greco", True),  # uno solo dei nomi
    ("Titolare: Luca Greco", "Maria Rosaria", "Greco", False),  # un parente: stesso cognome, altro nome
    ("Titolare: Maria De Rosa", "Maria", "De Luca", False),  # stesso nome, e solo un pezzo del cognome
    ("Titolare: Greco", "", "Greco", True),  # un profilo senza nome: basta il cognome
])
def test_the_user_is_found_in_the_document_however_their_name_is_written(text, first, last, is_mine):
    assert (document_note({"name": "d.pdf", "text": text}, first, last) == "") is is_mine
