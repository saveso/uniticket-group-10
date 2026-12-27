"""Cosa manca in un modulo, e come lo viene a sapere il modello prima di rispondere."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agents.answer import ALREADY_SAID
from app.agents.form_filler import ShowProgress
from app.client.api import FieldValidationError, FormValidationResult
from app.client.context import MemoryContext, UserContext
from app.forms.progress import describe, email_note, form_progress, status_text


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


def run(state, validation, messages=None, user=None):
    """Cosa legge il modello dopo il middleware, e la chiamata di validazione."""
    api = SimpleNamespace(validate_form=validation)
    request = SimpleNamespace(state=state, messages=messages or [HumanMessage("ciao")],
                              runtime=SimpleNamespace(context=SimpleNamespace(uniticket=api, category_id=7, user=user)))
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


# --- la memoria nello stesso turno: quello che è appena successo conta già ------------------------------------

FORM = {"fields": [item("telefono"), {**item("residente_in"), "label": "Residente in"}, {**item("cap"), "label": "CAP"},
                   {**item("struttura"), "label": "Dipartimento di afferenza"}, item("nome")]}
VALUES = {"telefono": "347 1234567", "residente_in": "Via Popilia 12", "cap": "87100", "struttura": "Dipartimento di Fisica"}
WHOLE = "indirizzo = {{campo:residente_in}}, {{campo:cap}} (field"


def memory_part(memory, *steps, values=VALUES):
    """La parte sulla memoria di quello che il modello legge, dopo le chiamate già fatte in questo turno."""
    turn = [HumanMessage("ecco")]
    for n, (name, result) in enumerate(steps):
        turn += [AIMessage("", tool_calls=[{"name": name, "args": {}, "id": f"c{n}"}]),
                 ToolMessage(json.dumps({"ok": True, **result}), tool_call_id=f"c{n}", name=name)]
    user = UserContext(first_name="Ada", last_name="Prova", email="ada@x.it", identifier=None, is_employee=False, memory=memory)
    return run({"form_schema": FORM, "form_fields": values}, AsyncMock(), turn, user)[-1].partition("#Memory#")[2]


def test_after_a_yes_the_model_is_told_what_is_still_to_remember_and_not_to_ask_again():
    note = memory_part(MemoryContext(), ("set_memory", {"enabled": True}),
                       ("remember", {"key": "cellulare", "value": "3471234567"}),
                       ("remember", {"key": "dipartimento", "value": "Dipartimento di Fisica"}))

    assert "Memory is on" in note and "never asked" not in note
    # il dipartimento è già ricordato con l'altro nome: chiederlo di nuovo costa una chiamata e lo scrive due volte
    assert "indirizzo = " in note and "cellulare" not in note and "struttura_di_afferenza" not in note


def test_after_a_no_the_model_is_not_told_to_ask():
    assert "never asked" in memory_part(MemoryContext())
    assert memory_part(MemoryContext(), ("set_memory", {"enabled": False})) == ""


def test_the_street_remembered_before_the_rest_was_written_is_completed_once():
    on = MemoryContext(enabled=True, asked=True, values={"cellulare": "347 1234567", "struttura_di_afferenza": "Dipartimento di Fisica"})
    street, whole = ({"key": "indirizzo", "value": value} for value in ("Via Popilia 12", "Via Popilia 12, 87100"))

    # scritti a mano nella pagina: il modello legge i segnaposto
    assert WHOLE in memory_part(on, ("remember", street))
    assert memory_part(on, ("remember", street), ("remember", whole)) == ""
    # il modello ha ripetuto la sola via: non si insiste
    assert memory_part(on, ("remember", street), ("remember", street)) == ""
    # non c'è altro da aggiungere
    assert memory_part(on, ("remember", street), values={**VALUES, "cap": ""}) == ""


@pytest.mark.parametrize("remembered, proposed", [
    ("Via Popilia 12", True),  # ricordata a metà in un altro modulo
    ("Via Popilia 12, Cosenza", False), ("via Popilia 12, 87100 Cosenza (CS)", False),  # già completo, scritto in altro modo
])
def test_only_a_bare_street_in_memory_is_completed(remembered, proposed):
    memory = MemoryContext(enabled=True, asked=True, values={
        "cellulare": "347 1234567", "struttura_di_afferenza": "Dipartimento di Fisica", "indirizzo": remembered})
    assert (WHOLE in memory_part(memory)) is proposed


def email_field(label, type="email"):
    return {"fields": [item("nome"), item("posta", type, label=label)]}


@pytest.mark.parametrize("label, asks", [
    # le etichette dei moduli veri
    ("Per favore, inserisci il tuo indirizzo email istituzionale", True), ("Indirizzo di posta elettronica istituzionale", True),
    ("e-mail Unical", True), ("Indirizzo email istituzionale (indicata in Eligo):", True),
    # un'altra email, di altri o la casella di cui si parla
    ("E-mail", False), ("Email Personale", False), ("Indirizzo email istituzionale del responsabile della struttura:", False),
    ("Indirizzo mail @unical di cui si chiede il reset", False), ("E-mail docente referente", False),
])
def test_only_a_field_that_asks_for_the_institutional_email_says_that_the_user_has_one(label, asks):
    assert bool(email_note(email_field(label), {}, "ada@studenti.unical.it")) is asks


@pytest.mark.parametrize("email, institutional", [
    ("ada.rossi@unical.it", True), ("Ada@Dimes.UniCal.it", True), ("ada@example.com", False), ("ada@finta-unical.it", False),
    ("ada@unical.it.example.com", False), ("", False),
])
def test_an_email_is_institutional_only_in_the_domain_of_the_university(email, institutional):
    assert bool(email_note(email_field("Email istituzionale"), {}, email)) is institutional


def test_the_model_is_told_until_the_field_is_written_and_never_reads_the_address():
    ada = UserContext(first_name="Ada", last_name="Rossi", email="ada@studenti.unical.it", identifier=1, is_employee=False)
    schema = email_field("Email istituzionale")
    before = run({"form_schema": schema, "form_fields": {}}, None, user=ada)[-1]
    assert "{{EMAIL}}, is their institutional address" in before and "- posta | Email istituzionale" in before
    assert "ada@" not in before
    after = run({"form_schema": schema, "form_fields": {"posta": "ada@studenti.unical.it"}}, None, user=ada)[-1]
    assert "institutional address" not in after
