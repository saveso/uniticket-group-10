"""L'ingresso dell'estensione del browser: il modulo arriva dalla pagina, il cookie di uniTicket non serve."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app import main
from app.client.api import FormSchema, UniTicketAPI
from app.client.page import PageClient

FORM = {"category_id": 7, "module_id": 7, "name": "Prova", "structure_name": "ICT", "fields": [
    {"id": "oggetto", "label": "Oggetto", "type": "text", "required": True, "constraints": {"max_length": 5, "min_length": 2},
     "initial_value": None},
    {"id": "email", "label": "Email", "type": "email", "required": False, "constraints": {}, "initial_value": None},
    {"id": "eta", "label": "Età", "type": "integer", "required": False, "constraints": {"min_value": 0, "max_value": 120},
     "initial_value": None},
    {"id": "sede", "label": "Sede", "type": "choice", "required": True,
     "constraints": {"choices": [{"value": "A", "label": "A"}]}, "initial_value": None},
    {"id": "allegato", "label": "Allegato", "type": "file", "required": True, "constraints": {}, "initial_value": None},
]}
BODY = {"threadId": "t1", "runId": "r1", "state": {"category_id": 7}, "messages": [], "tools": [], "context": [],
        "forwardedProps": {}, "user": {"first_name": "Mario", "last_name": "Rossi", "email": "m@r.it"}}


def validate(values):
    return asyncio.run(PageClient(FormSchema.model_validate(FORM)).validate_form(7, values))


def test_the_page_client_can_be_used_like_uniticket():
    assert isinstance(PageClient(), UniTicketAPI)


def test_the_form_comes_from_the_page_and_only_that_one():
    client = PageClient(FormSchema.model_validate(FORM))
    assert asyncio.run(client.get_form_schema(7)).name == "Prova"
    with pytest.raises(ValueError):
        asyncio.run(client.get_form_schema(8))
    with pytest.raises(ValueError):
        asyncio.run(PageClient().get_form_schema(7))


def test_a_form_filled_in_the_right_way_has_no_problems():
    result = validate({"oggetto": "ciao", "email": "m@r.it", "eta": "30", "sede": "A"})
    # l'allegato lo aggiunge l'utente nella pagina: non è un problema
    assert result.valid and not result.errors and not result.missing_fields


def test_missing_and_wrong_values_are_told_apart():
    result = validate({"oggetto": "troppo lungo", "email": "mario", "eta": "130"})
    assert result.missing_fields == ["sede"]
    assert [error.field for error in result.errors] == ["oggetto", "email", "eta"]
    assert [error.field for error in validate({"oggetto": "x", "sede": "B", "eta": "-1"}).errors] == ["oggetto", "eta", "sede"]


def test_the_entry_is_closed_unless_it_is_turned_on(monkeypatch):
    monkeypatch.delenv("EXTENSION_ENABLED", raising=False)
    client = TestClient(main.app)
    assert client.post("/extension/conversation", json=BODY).status_code == 404
    assert client.get("/extension/conversation/t1/messages").status_code == 404


def test_a_message_from_the_extension_uses_the_form_of_the_page(monkeypatch):
    monkeypatch.setenv("EXTENSION_ENABLED", "1")
    # con l'estensione nessuno deve aprire un client con la sessione dell'utente
    monkeypatch.setattr(main, "UniTicketClient", None)
    seen = {}

    class Agent:
        def for_request(self, context):
            seen["context"] = context
            return self

        async def run(self, input_data):
            for event in ():
                yield event

    monkeypatch.setattr(main, "agent", Agent())
    client = TestClient(main.app)

    assert client.post("/extension/conversation", json={**BODY, "form_schema": FORM}).status_code == 200
    context = seen["context"]
    assert (context.category_id, context.user.first_name) == (7, "Mario")
    assert asyncio.run(context.uniticket.get_form_schema(7)).fields[0].id == "oggetto"
    assert client.post("/extension/conversation", json={**BODY, "form_schema": {"fields": "?"}}).status_code == 422


def test_the_usual_entry_still_wants_the_session():
    assert TestClient(main.app).post("/conversation", json=BODY).status_code == 422
