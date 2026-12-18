"""Allegare al modulo il documento dato in chat: solo in un campo allegato, e il file lo mette il widget."""

import asyncio
import json

import pytest
from types import SimpleNamespace

from ag_ui.core import EventType, ToolCallResultEvent
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from app.ag_ui.agent import NOT_APPLIED, SHOWN_RESULTS, for_browser
from app.forms.progress import form_progress, status_text
from app.tools import form_filler

CONTRACT = {"name": "contratto.pdf", "text": "Titolare: prof. Aldo Ferri."}
SCHEMA = {"fields": [
    {"id": "titolare", "label": "Titolare", "type": "text", "required": True, "constraints": {}},
    {"id": "contratto", "label": "Contratto in essere", "type": "file", "required": True, "constraints": {}},
    {"id": "viaggi", "label": "Viaggi", "type": "array", "required": True, "constraints": {}},
]}


YES = [HumanMessage("Ti ho allegato un documento"), AIMessage("Vuoi che lo alleghi al contratto?"), HumanMessage("sì")]


def attach(field_id, document=CONTRACT, schema=SCHEMA, messages=YES):
    runtime = SimpleNamespace(state={"document": document, "form_schema": schema, "form_fields": {},
                                     "messages": messages}, tool_call_id="call-attach")
    return asyncio.run(form_filler.attach_document.coroutine(field_id, runtime))


def test_the_document_goes_to_an_attachment_field_and_counts_as_given_until_the_widget_answers():
    result = attach("contratto")

    assert isinstance(result, Command)
    assert result.update["form_fields"] == {"contratto": "contratto.pdf"}
    assert json.loads(result.update["messages"][0].content) == {"ok": True, "field_id": "contratto", "name": "contratto.pdf"}


def test_only_an_attachment_field_of_the_open_form_can_take_the_document():
    for field_id in ("titolare", "viaggi", "inventato"):
        result = attach(field_id)

        assert result["ok"] is False
        assert result["attachment_fields"] == [{"id": "contratto", "label": "Contratto in essere"}]


def test_without_a_document_there_is_nothing_to_attach():
    result = attach("contratto", document=None)

    assert result["ok"] is False
    assert "documento" in result["error"]


def test_the_assistant_is_told_it_may_offer_the_document_only_when_there_is_an_attachment_field():
    with_field = status_text(form_progress(SCHEMA, {}), {}, document="contratto.pdf")
    without_document = status_text(form_progress(SCHEMA, {}), {})
    no_field = status_text(form_progress({"fields": SCHEMA["fields"][:1]}, {}), {}, document="contratto.pdf")

    assert "«contratto.pdf»" in with_field and "only after the user says yes or asks for it" in with_field
    # se lo chiede l'utente si allega anche un documento che non sembra il file richiesto
    assert "If the user asks you to attach it, do it" in with_field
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


@pytest.mark.parametrize("last, agreed", [
    ("sì", True), ("Si, allegalo pure.", True), ("ok", True), ("allegalo comunque", True), ("allega anche il file", True),
    ("yes, attach it", True), ("va bene", True),
    ("Ti ho allegato un documento: compila il modulo con quello che trovi lì.", False),
    ("il documento si trova in allegato", False), ("no, lo aggiungo io", False),
])
def test_the_document_is_attached_only_if_the_last_message_says_yes_or_asks_for_it(last, agreed):
    result = attach("contratto", messages=[AIMessage("Vuoi che lo alleghi?"), HumanMessage(last)])

    assert isinstance(result, Command) is agreed
    if not agreed:
        assert result["ok"] is False and "chiediglielo" in result["error"]

