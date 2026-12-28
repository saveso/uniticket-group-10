"""Le celle di una tabella si compilano come i campi normali, anche nelle righe che nella pagina non ci sono ancora."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import ToolMessage
from langgraph.types import Command

from app.agents.form_filler import FORM_FILLER_SYSTEM_PROMPT
from app.client.api import FormSchema
from app.client.client import UniTicketClient
from app.client.context import MemoryContext, UserContext
from app.client.page import PageClient
from app.forms.memory import to_remember
from app.forms.progress import email_note, form_progress
from app.forms.tables import MAX_ROWS, removed_rows_note, table_note, with_first_rows, with_row_counts, with_rows
from app.privacy import sensitive, written_by_agent
from app.tools.form_filler import set_field

TABLE = "il_rilascio_del_seguente_certificato"
CELL = f"{TABLE}-0-certificato_di_"
ADA = UserContext(first_name="Ada", last_name="Rossi", email="ada@unical.it", identifier=1, is_employee=False,
                  memory=MemoryContext(enabled=True, asked=True))


def field(id, label, type="text", required=True, **more):
    return {"id": id, "label": label, "type": type, "required": required, "constraints": {}, "initial_value": None, **more}


CERTIFICATE = field(TABLE, "il rilascio del seguente certificato", "array", fields=[
    field("certificato_di_", "Certificato di", "choice", False,
          constraints={"choices": [{"value": "", "label": "Scegli una opzione"}, {"value": "LAUREA", "label": "LAUREA"}]})])


def form(*fields):
    return FormSchema.model_validate({"category_id": 7, "module_id": 1, "name": "Certificato", "fields": list(fields)})


def opened(*fields):
    """Lo schema come arriva al modello."""
    return with_first_rows(form(*fields)).model_dump(exclude_unset=True)


def ids(items):
    return [item["id"] for item in items]


def test_the_first_row_of_a_required_table_has_the_names_of_the_page():
    schema = opened(field("matricola", "Matricola"), CERTIFICATE, field("documento", "Documento", "file"))

    assert ids(schema["fields"]) == ["matricola", CELL, "documento"]
    cell = schema["fields"][1]
    assert cell["label"] == "il rilascio del seguente certificato: Certificato di"
    assert (cell["type"], cell["table"]) == ("choice", TABLE)


def test_an_optional_table_is_never_asked_but_says_the_names_of_its_cells():
    schema = opened({**CERTIFICATE, "required": False})

    assert ids(schema["fields"]) == [TABLE]
    assert ids(schema["fields"][0]["fields"]) == [CELL]
    assert form_progress(schema, {}).complete


def test_a_table_of_attachments_stays_with_the_user():
    table = field("allegati", "Allegati", "array", False, fields=[field("allegato", "Allegato", "file")])

    assert opened(table)["fields"] == [table]
    assert table_note(opened(table)) == ""


ROW = [field("nome", "Nome"), field("cfu", "CFU")]


@pytest.mark.parametrize("required", [True, False])
def test_a_row_that_was_started_has_to_be_finished(required):
    schema = opened(field("esami", "Esami", "array", required, fields=ROW))
    values = {"esami-0-nome": "Algebra", "esami-0-cfu": "6", "esami-1-nome": "Fisica", "esami-2-nome": ""}

    missing = form_progress(with_rows(schema, values), values).to_ask
    assert [(item["id"], item["label"]) for item in missing] == [("esami-1-cfu", "Esami: CFU (riga 2)")]


@pytest.mark.parametrize("field_id, written", [
    ("esami-0-nome", True), ("esami-1-nome", True), (f"esami-{MAX_ROWS - 1}-nome", True), (f"esami-{MAX_ROWS}-nome", False),
    ("esami-1-inventata", False), ("esami-nome", False), ("nome", False),
])
@pytest.mark.parametrize("required", [True, False])
def test_the_model_can_write_in_a_row_that_is_not_there_yet(field_id, written, required):
    schema = opened(field("esami", "Esami", "array", required, fields=ROW))
    runtime = SimpleNamespace(context=SimpleNamespace(category_id=7), state={"form_schema": schema, "form_fields": {}},
                              tool_call_id="1")
    result = asyncio.run(set_field.coroutine(field_id, "Algebra", runtime))

    assert isinstance(result, Command) is written
    if written:
        assert result.update["form_fields"] == {field_id: "Algebra"}


def test_an_option_is_checked_in_every_row():
    runtime = SimpleNamespace(context=SimpleNamespace(category_id=7), tool_call_id="1",
                              state={"form_schema": opened(CERTIFICATE), "form_fields": {CELL: "LAUREA"}})
    result = asyncio.run(set_field.coroutine(f"{TABLE}-1-certificato_di_", "INVENTATA", runtime))

    assert [item["value"] for item in result["allowed_values"]] == ["", "LAUREA"]


def test_the_whole_row_is_asked_only_when_the_page_does_not_say_which_columns_are_required():
    row = [field("nome", "Nome", required=False), field("cfu", "CFU", required=False)]
    said = [field("nome", "Nome"), field("cfu", "CFU", required=False)]

    assert ids(form_progress(opened(field("esami", "Esami", "array", fields=row)), {}).to_ask) == ["esami-0-nome", "esami-0-cfu"]
    assert ids(form_progress(opened(field("esami", "Esami", "array", fields=said)), {}).to_ask) == ["esami-0-nome"]


def test_the_table_is_missing_until_its_row_is_written():
    schema = opened(CERTIFICATE)

    assert ids(form_progress(schema, {}).to_ask) == [CELL]
    assert form_progress(schema, {CELL: "LAUREA"}).complete
    assert not form_progress(schema, {}).on_the_page


def test_a_second_entry_is_a_new_row_and_not_another_request():
    # il prompt diceva ancora "You cannot fill tables": il modello mandava l'utente a fare una seconda richiesta
    assert "new row of this same request" in table_note(opened(CERTIFICATE))
    assert "fill tables" not in FORM_FILLER_SYSTEM_PROMPT


def test_only_a_form_with_a_table_says_how_to_fill_it():
    assert "Aggiungi inserimento" in table_note(opened(CERTIFICATE))
    assert "Aggiungi inserimento" in table_note(opened({**CERTIFICATE, "required": False}))
    assert table_note(opened(field("nome", "Nome"))) == ""


def test_uniticket_is_told_how_many_rows_there_are():
    schema = opened(CERTIFICATE)
    counts = lambda values: with_row_counts(schema, values)[f"{TABLE}-TOTAL_FORMS"]

    assert counts({CELL: "LAUREA"}) == 1
    assert counts({CELL: "LAUREA", f"{TABLE}-1-certificato_di_": "LAUREA"}) == 2
    assert counts({CELL: "LAUREA", f"{TABLE}-1-certificato_di_": ""}) == 1
    assert with_row_counts(opened(field("nome", "Nome")), {"nome": "Ada"}) == {"nome": "Ada"}


@pytest.mark.parametrize("email_label", ["Email", "Email istituzionale"])
def test_the_data_in_a_table_can_be_of_other_people(email_label):
    schema = opened(field("referenti", "Referenti", "array", fields=[
        field("telefono", "Telefono"), field("email", email_label, "email")]))

    assert to_remember(schema, {"referenti-0-telefono": "3331112223"}, ADA) == []
    assert email_note(schema, {}, ADA.email) == ""


@pytest.mark.parametrize("field_id, hidden", [("sedi-0-indirizzo", True), ("sedi-1-cap", True), ("sedi-0-nome", False)])
def test_a_personal_datum_is_recognized_in_a_row_too(field_id, hidden):
    assert sensitive(field_id) is hidden


def test_both_sites_give_the_first_row():
    page = PageClient(form(CERTIFICATE))
    answer = httpx.MockTransport(lambda request: httpx.Response(200, json=form(CERTIFICATE).model_dump(exclude_unset=True)))
    django = UniTicketClient.__new__(UniTicketClient)
    django._client = httpx.AsyncClient(transport=answer, base_url="http://uniticket")

    for client in (page, django):
        assert [item.id for item in asyncio.run(client.get_form_schema(7)).fields] == [CELL]


def test_the_page_checks_the_row_like_the_other_fields():
    page = PageClient(form(CERTIFICATE))

    assert asyncio.run(page.validate_form(7, {CELL: "LAUREA"})).valid
    assert asyncio.run(page.validate_form(7, {})).missing_fields == [CELL]
    for cell in (CELL, f"{TABLE}-1-certificato_di_"):
        assert [error.field for error in asyncio.run(page.validate_form(7, {CELL: "LAUREA", cell: "INVENTATA"})).errors] == [cell]


WRITTEN = {"matricola": "231", CELL: "LAUREA", f"{TABLE}-1-certificato_di_": "LAUREA"}


@pytest.mark.parametrize("values, told", [
    (WRITTEN, False),
    ({"matricola": "231", CELL: "LAUREA"}, True),  # tolta la seconda riga
    ({"matricola": "231"}, True),  # tolta la prima: uniTicket svuota quella che resta
    ({CELL: "LAUREA", f"{TABLE}-1-certificato_di_": "LAUREA"}, False),  # manca un campo che non è in una tabella
    ({}, False),  # la pagina è stata ricaricata
])
def test_a_row_removed_by_the_user_is_not_written_again(values, told):
    assert bool(removed_rows_note(opened(field("matricola", "Matricola"), CERTIFICATE), values, WRITTEN)) is told


def test_rows_written_in_another_form_were_not_removed_from_this_one():
    message = ToolMessage(json.dumps({"ok": True, "category_id": 7, "field_id": CELL, "value": "LAUREA"}), tool_call_id="1")

    assert written_by_agent([message], 7) == written_by_agent([message]) == {CELL: "LAUREA"}
    assert written_by_agent([message], 8) == {}
