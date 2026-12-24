"""Cosa manca in un modulo, e come lo viene a sapere il modello prima di rispondere."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agents.answer import ALREADY_SAID
from app.agents.form_filler import ShowProgress
from app.client.api import FieldValidationError, FormValidationResult
from app.forms.progress import describe, form_progress, status_text


def item(id, type="text", required=True, **extra):
    return {"id": id, "label": id.capitalize(), "type": type, "required": required, "constraints": {}, **extra}


DECLARATION = item("condizioni", "boolean", constraints={"must_be_true": True})
SCHEMA = {"fields": [item("nome"), item("telefono"), item("note", required=False), item("codice", "hidden"),
                     item("fisso", disabled=True), item("documento", "file"), item("viaggi", "array"), DECLARATION]}


def ids(items):
    return [entry["id"] for entry in items]


def test_what_is_missing_is_divided_by_who_has_to_give_it():
    progress = form_progress(SCHEMA, {"nome": "Ada"})

    assert ids(progress.to_ask) == ["telefono"]
    assert ids(progress.to_confirm) == ["condizioni"]
    assert ids(progress.on_the_page) == ["documento", "viaggi"]
    assert not progress.complete


def test_the_assistant_is_done_even_if_the_user_still_has_to_add_a_file():
    progress = form_progress(SCHEMA, {"nome": "Ada", "telefono": "0984", "condizioni": True})

    assert progress.complete
    assert ids(progress.on_the_page) == ["documento", "viaggi"]


def test_a_declaration_that_is_not_accepted_is_still_missing_and_zero_is_an_answer():
    schema = {"fields": [DECLARATION, item("figli", "integer")]}

    progress = form_progress(schema, {"condizioni": False, "figli": 0})

    assert ids(progress.to_confirm) == ["condizioni"]
    assert progress.to_ask == []


def test_only_a_few_options_are_listed_without_the_empty_one():
    few = item("ruolo", "choice", constraints={"choices": [{"value": "", "label": "Scegli"}, {"value": " PTA", "label": " PTA"}]})
    many = item("edificio", "choice", constraints={"choices": [{"value": str(n), "label": str(n)} for n in range(1, 40)]})

    assert describe(few).endswith("options: PTA")
    assert describe(many).endswith("39 options, see the schema")


def run(state, validation, messages=None):
    """Cosa legge il modello dopo il middleware, e la chiamata di validazione."""
    api = SimpleNamespace(validate_form=validation)
    request = SimpleNamespace(state=state, messages=messages or [HumanMessage("ciao")],
                              runtime=SimpleNamespace(context=SimpleNamespace(uniticket=api, category_id=7)))
    request.override = lambda messages: SimpleNamespace(messages=messages)

    async def handler(received):
        return [message.content for message in received.messages]

    return asyncio.run(ShowProgress().awrap_model_call(request, handler))


def test_the_model_reads_the_status_last_and_the_form_is_not_checked_while_something_is_missing():
    validation = AsyncMock()

    read = run({"form_schema": SCHEMA, "form_fields": {"nome": "Ada"}}, validation)

    assert read[0] == "ciao"
    assert "telefono | Telefono | text" in read[-1]
    assert "Nothing left to ask" not in read[-1]
    validation.assert_not_called()


DONE = {"nome": "Ada", "telefono": "0984", "condizioni": True}


@pytest.mark.parametrize("validation, expected", [
    (AsyncMock(return_value=FormValidationResult(valid=True, missing_fields=[], errors=[])), "no problems"),
    (AsyncMock(return_value=FormValidationResult(valid=False, missing_fields=[], errors=[
        FieldValidationError(field="telefono", code="invalid", message="Solo cifre")])), "telefono | Telefono | Solo cifre"),
    (AsyncMock(side_effect=httpx.ConnectError("offline")), "could not check"),
])
def test_a_complete_form_is_checked_by_uniticket_before_the_model_answers(validation, expected):
    read = run({"form_schema": SCHEMA, "form_fields": DONE}, validation)

    validation.assert_awaited_once_with(7, DONE)
    assert expected in read[-1]
    assert ("no problems" in read[-1]) == (expected == "no problems")


def test_after_a_text_written_with_the_tools_the_model_is_told_not_to_repeat_it():
    call = {"name": "set_field", "args": {"field_id": "nome", "value": "Ada"}, "id": "c1"}
    turn = [HumanMessage("compila"), AIMessage("Ho inserito il nome.", tool_calls=[call]),
            ToolMessage("ok", tool_call_id="c1")]
    state = {"form_schema": SCHEMA, "form_fields": {"nome": "Ada"}}

    assert ALREADY_SAID in run(state, AsyncMock(), turn)[-1]
    # senza testo prima dei tool non c'è niente da non ripetere
    silent = [turn[0], AIMessage("", tool_calls=[call]), turn[2]]
    assert ALREADY_SAID not in run(state, AsyncMock(), silent)[-1]
    # un testo di un turno precedente non conta
    assert ALREADY_SAID not in run(state, AsyncMock(), [*turn, HumanMessage("grazie")])[-1]


def test_without_the_schema_nothing_is_said_about_what_is_missing():
    assert run({"form_schema": {"error": "Servizio UniTicket non raggiungibile."}, "form_fields": {}}, AsyncMock()) == ["ciao"]


def test_the_status_does_not_call_complete_a_form_with_problems():
    text = status_text(form_progress(SCHEMA, DONE), DONE, ["telefono | Telefono | Solo cifre"])

    assert "fix them" in text
    assert "Nothing left to ask" not in text


def test_a_complete_form_does_not_hide_a_request_for_another_service():
    handoff, language = "call triage_handoff", "in the language of the user's last message"

    complete, missing = status_text(form_progress(SCHEMA, DONE), DONE, []), status_text(form_progress(SCHEMA, {}), {})

    assert handoff in complete and handoff not in missing
    assert language in complete and language in missing
