"""L'ingresso dell'estensione del browser: il modulo arriva dalla pagina, il cookie di uniTicket non serve."""

import asyncio
import base64
import importlib.util
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.ag_ui.mapper import map_conversation_context
from app.client.api import FormSchema, UniTicketAPI
from app.client import page_document, page_questions
from app.client.page import PageClient
from app.client.page_questions import PageQuestions
from app.client.page_user import with_taxpayer_data
from app.client.page_search import PageSearch
from helpers import ids, make_category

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


CATALOG = [make_category(1, "Wi-Fi", structure_id=1, structure_name="ICT"),
           make_category(2, "Visita al museo", structure_id=2, structure_name="Museo"),
           make_category(3, "Visita ai laboratori", structure_id=1, structure_name="ICT")]


def fake_search(sent):
    """Un modello di embedding finto: una dimensione per parola, quindi è vicino chi ha le stesse parole."""
    words = ["wi-fi", "visita", "museo", "laboratori"]

    def handler(request):
        texts = json.loads(request.content)["input"]
        sent.append(texts)
        return httpx.Response(200, json={"embeddings": [[float(word in text.lower()) for word in words] for text in texts]})

    return PageSearch("http://ollama", httpx.MockTransport(handler))


def test_the_catalogue_of_the_page_is_searched_by_meaning():
    sent = []
    client = PageClient(None, CATALOG, fake_search(sent))

    async def run():
        first = await client.search_ticket_categories("visita museo")
        second = await client.search_ticket_categories("visita museo", excluded_category_ids=[2])
        third = await client.search_ticket_categories("visita museo", structure_ids=[1])
        return first, second, third

    first, second, third = asyncio.run(run())
    assert ids(first) == [2, 3, 1]
    assert ids(second) == ids(third) == [3, 1]
    # i vettori del catalogo si calcolano una volta sola, con lo stesso testo che indicizza uniTicket
    assert sent == [["Wi-Fi\n", "Visita al museo\n", "Visita ai laboratori\n"], *[["query: visita museo"]] * 3]
    assert [structure.name for structure in asyncio.run(client.get_structures())] == ["ICT", "Museo"]


def test_the_search_in_the_page_gives_as_many_results_as_uniticket():
    client = PageClient(None, [make_category(i) for i in range(1, 121)], fake_search([]))

    assert len(asyncio.run(client.search_ticket_categories("trasferta, DIMES"))) == 100


def test_without_a_catalogue_the_search_says_that_it_does_not_work():
    with pytest.raises(ValueError):
        asyncio.run(PageClient().search_ticket_categories("wifi"))
    assert asyncio.run(PageClient(None, []).search_ticket_categories("wifi")) == []


FISCAL_CODE = Path(__file__).parents[2] / "uniticket/extensions/assistant/fiscal_code.py"


@pytest.mark.skipif(not FISCAL_CODE.exists(), reason="nell'immagine dell'agente non c'è il codice di Django")
def test_the_fiscal_code_of_the_page_is_read_like_django_does(monkeypatch):
    spec = importlib.util.spec_from_file_location("app.fiscal_code", FISCAL_CODE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setitem(sys.modules, "app.fiscal_code", module)
    user = {**BODY["user"], "identifier": 251003, "is_employee": True}

    # quello che manda il browser al posto dei dati ricavati non conta
    read = map_conversation_context({"user": with_taxpayer_data(
        {**user, "taxpayer_id": " rssmra02b14d086u ", "taxpayer_data": {"city": "Roma"}})})["user"]
    assert (read.identifier, read.is_employee) == (251003, True)
    assert (read.taxpayer_data.taxpayer_id, read.taxpayer_data.date, read.taxpayer_data.city) == (
        "RSSMRA02B14D086U", "2002-02-14", "Cosenza")

    for code in ("RSSMRA02B14D086X", "", None, 3):
        assert map_conversation_context({"user": with_taxpayer_data({**user, "taxpayer_id": code})})["user"].taxpayer_data is None


def test_without_the_fiscal_code_reader_the_rest_of_the_user_stays():
    assert with_taxpayer_data({"first_name": "Mario", "taxpayer_id": "RSSMRA02B14D086U"}) == {"first_name": "Mario"}


def ask_the_page(reply):
    """Una risposta dell'agente che a metà chiede due cose alla pagina; `reply` fa la parte del browser."""
    questions = PageQuestions()
    client = PageClient(questions=questions)

    async def answer():
        yield "inizio"
        yield json.dumps([await client.get_user_tickets(open_only=True), await client.get_user_ticket("x1")])

    async def run():
        parts, asked = [], []
        async for part in questions.stream(answer()):
            if not part.startswith("data: "):
                parts.append(part)
                continue
            event = json.loads(part.removeprefix("data: "))
            assert (event["type"], event["name"]) == ("CUSTOM", "page_question")
            question_id = event["value"].pop("id")
            asked.append(event["value"])
            reply(question_id, event["value"])
        return parts, asked

    return asyncio.run(run())


def test_sent_requests_are_asked_to_the_page_in_the_middle_of_the_answer():
    parts, asked = ask_the_page(lambda question_id, question: page_questions.receive(question_id, {"letto": question}))
    assert asked == [{"open_only": True}, {"code": "x1"}]
    assert parts[0] == "inizio" and json.loads(parts[1]) == [{"letto": question} for question in asked]
    assert page_questions._waiting == {}


def test_a_page_that_does_not_reply_does_not_block_the_answer(monkeypatch):
    monkeypatch.setattr(page_questions, "SECONDS", 0.01)
    parts, _ = ask_the_page(lambda question_id, question: None)
    assert ["Dashboard" in result["error"] for result in json.loads(parts[1])] == [True, True]
    assert page_questions._waiting == {}


def test_while_the_agent_is_silent_something_keeps_arriving(monkeypatch):
    """Chrome chiude la risposta dopo 30 secondi di silenzio: un commento SSE lo evita, e il widget lo ignora."""
    monkeypatch.setattr(page_questions, "WAIT", 0.01)

    async def slow():
        yield "inizio"
        await asyncio.sleep(0.05)
        yield "fine"

    async def run():
        return [part async for part in PageQuestions().stream(slow())]

    first, *silence, last = asyncio.run(run())
    assert (first, last) == ("inizio", "fine") and silence and set(silence) == {": attesa\n\n"}


def test_an_answer_that_fails_still_fails():
    async def broken():
        yield "inizio"
        raise RuntimeError("guasto")

    async def run():
        return [part async for part in PageQuestions().stream(broken())]

    with pytest.raises(RuntimeError, match="guasto"):
        asyncio.run(run())


def test_an_answer_nobody_waits_for_is_refused(monkeypatch):
    monkeypatch.setenv("EXTENSION_ENABLED", "1")
    assert TestClient(main.app).post("/extension/answer/" + "a" * 32, json={}).status_code == 404


def test_without_the_page_the_requests_are_not_available():
    assert "Dashboard" in asyncio.run(PageClient().get_user_tickets())["error"]


def test_the_entry_is_closed_unless_it_is_turned_on(monkeypatch):
    monkeypatch.delenv("EXTENSION_ENABLED", raising=False)
    client = TestClient(main.app)
    assert client.post("/extension/conversation", json=BODY).status_code == 404
    assert client.get("/extension/conversation/t1/messages").status_code == 404
    assert client.post("/extension/document", json=FILE).status_code == 404
    assert client.post("/extension/answer/x", json={}).status_code == 404


FILE = {"name": "a.pdf", "content": base64.b64encode(b"%PDF-1").decode()}


class Unreadable(Exception):
    status, detail = 422, "Non riesco a leggere questo PDF."


def reader(read_upload):
    """Al posto di document.py, che c'è solo nell'immagine dell'estensione."""
    return SimpleNamespace(read_upload=read_upload, Unreadable=Unreadable)


def refuse(name, content):
    raise Unreadable


@pytest.mark.parametrize("read_upload, answer", [
    (lambda name, content: {"name": name, "text": content.decode()}, {"status": 200, "name": "a.pdf", "text": "%PDF-1"}),
    (refuse, {"status": 422, "detail": "Non riesco a leggere questo PDF."}),
    (lambda name, content: 1 / 0, {"status": 500, "detail": "Non riesco a leggere il documento."}),
])
def test_a_document_is_read_by_the_agent(monkeypatch, read_upload, answer):
    monkeypatch.setenv("EXTENSION_ENABLED", "1")
    monkeypatch.setattr("app.document", reader(read_upload), raising=False)
    response = TestClient(main.app).post("/extension/document", json=FILE)
    assert response.status_code == 200 and response.json() == answer


def test_while_a_long_scan_is_read_something_keeps_arriving(monkeypatch):
    monkeypatch.setattr(page_document, "WAIT", 0.01)
    monkeypatch.setattr("app.document", reader(lambda name, content: time.sleep(0.1) or {"text": "ciao"}), raising=False)
    answer = TestClient(main.app)
    monkeypatch.setenv("EXTENSION_ENABLED", "1")
    body = answer.post("/extension/document", json=FILE).text
    assert body.startswith("  ") and json.loads(body) == {"status": 200, "text": "ciao"}


def test_without_the_reader_the_user_is_told(monkeypatch):
    monkeypatch.setenv("EXTENSION_ENABLED", "1")
    response = TestClient(main.app).post("/extension/document", json=FILE)
    assert response.json()["status"] == 503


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
    assert client.post("/extension/conversation", json={**BODY, "catalog": [{"id": "?"}]}).status_code == 422


def test_the_usual_entry_still_wants_the_session():
    assert TestClient(main.app).post("/conversation", json=BODY).status_code == 422
