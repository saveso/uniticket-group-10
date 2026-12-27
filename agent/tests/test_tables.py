"""La prima riga di una tabella obbligatoria si compila come i campi normali; le altre righe le aggiunge l'utente."""

import asyncio

import httpx
import pytest

from app.client.api import FormSchema
from app.client.client import UniTicketClient
from app.client.context import MemoryContext, UserContext
from app.client.page import PageClient
from app.forms.memory import to_remember
from app.forms.progress import email_note, form_progress
from app.forms.tables import table_note, with_first_rows, with_row_counts
from app.privacy import sensitive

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
    assert (cell["type"], cell["first_row_of"]) == ("choice", TABLE)


def test_an_optional_table_has_no_row_on_the_page_and_stays_as_it_is():
    table = {**CERTIFICATE, "required": False}

    assert opened(table)["fields"] == [table]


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


def test_only_a_form_with_a_required_table_says_how_to_fill_it():
    assert "Aggiungi inserimento" in table_note(opened(CERTIFICATE))
    assert table_note(opened({**CERTIFICATE, "required": False}, field("nome", "Nome"))) == ""


def test_uniticket_is_told_how_many_rows_there_are():
    schema = opened(CERTIFICATE)
    counts = lambda values: with_row_counts(schema, values)[f"{TABLE}-TOTAL_FORMS"]

    assert counts({CELL: "LAUREA"}) == 1
    assert counts({CELL: "LAUREA", f"{TABLE}-1-certificato_di_": "LAUREA"}) == 2  # la seconda l'ha aggiunta l'utente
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
    assert [error.field for error in asyncio.run(page.validate_form(7, {CELL: "INVENTATA"})).errors] == [CELL]
