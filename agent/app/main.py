"""FastAPI AG-UI backend for UniTicket."""

import asyncio
import logging
import os
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Annotated, Any

from ag_ui.core import RunAgentInput
from ag_ui.encoder import EventEncoder
from fastapi import Depends, FastAPI, HTTPException, Header, Request
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Base64Bytes, BaseModel, Field, TypeAdapter

from .client.api import FormSchema, TicketCategory, UniTicketAPI
from .client.client import UniTicketClient
from .conversations import DAY, ConversationStore, open_store, retention_days, shown_messages
from .client.context import ConversationContext
from .client.page import PageClient
from .client.page_document import document_answer
from .client.page_questions import PageQuestions, receive
from .client.page_search import PageSearch
from .client.page_user import with_taxpayer_data
from .ag_ui.mapper import map_conversation_context

from .graph import create_graph
from .ag_ui.agent import UniTicketAgent

logger = logging.getLogger(__name__)
# di default nel log escono solo i warning: così vediamo anche i verdetti del guardrail
logging.basicConfig(level=logging.WARNING)
logging.getLogger("app.guardrail").setLevel(logging.INFO)
# una riga per ogni risposta del modello: lunghezza del testo e tool chiamati (app/agents/answer.py)
logging.getLogger("app.agents.answer").setLevel(logging.INFO)
# per ogni ricerca: quanti moduli, i tempi, la stima di Jev e la decisione (app/tools/triage.py, app/decision/rules.py)
logging.getLogger("app.tools.triage").setLevel(logging.INFO)
logging.getLogger("app.decision").setLevel(logging.INFO)
# dove stanno le conversazioni e quante se ne cancellano (app/conversations.py)
conversations_log = logging.getLogger("app.conversations")
conversations_log.setLevel(logging.INFO)


def build_agent(store: ConversationStore) -> UniTicketAgent:
    return UniTicketAgent(
        name="uniticket",
        graph=create_graph(checkpointer=store.checkpointer),
        emit_raw_events=False,
        config={"recursion_limit": 12}, # <-- Quante iterazioni può fare l'agente per uno step, serve per evitare loop strani
    )


# In memoria finché l'app non parte: con AGENT_DB_PATH, all'avvio, le conversazioni passano su SQLite.
store = ConversationStore(InMemorySaver())
agent = build_agent(store)


async def forget_old_conversations(conversations: ConversationStore, days: int) -> None:
    """All'avvio e poi una volta al giorno cancella le conversazioni non usate da `days` giorni."""
    while True:
        try:
            old = await conversations.forget_older_than(days)
            if old:
                conversations_log.info("Cancellate %d conversazioni non usate da %d giorni", len(old), days)
        except Exception:
            conversations_log.exception("Non sono riuscito a cancellare le conversazioni vecchie")
        await asyncio.sleep(DAY)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global agent, store
    path = os.getenv("AGENT_DB_PATH", "")
    days = retention_days()
    async with open_store(path) as saved:
        store, agent = saved, build_agent(saved)
        conversations_log.info("Conversazioni %s, cancellate dopo %d giorni senza uso",
                               f"in {path}" if path else "in memoria", days)
        cleaner = asyncio.create_task(forget_old_conversations(saved, days))
        try:
            yield
        finally:
            cleaner.cancel()


app = FastAPI(title="UniTicket assistant", lifespan=lifespan)


# Un giorno farà dei controlli seri... forse
def require_session_cookie(cookie: str = Header(alias="Cookie")) -> str:
    if not cookie or not cookie.strip():
        raise HTTPException(status_code=401, detail="Session cookie required")
    return cookie


@app.post("/conversation")
async def run_agent(input_data: RunAgentInput, request: Request, session_cookie: str = Depends(require_session_cookie)):
    return await answer(input_data, request, await request.json(),
                        lambda: UniTicketClient(session_cookie=session_cookie))


async def answer(input_data: RunAgentInput, request: Request, request_data: dict[str, Any],
                 open_uniticket: Callable[[], AbstractAsyncContextManager[UniTicketAPI]]) -> StreamingResponse:
    # Based on the official ag_ui_langgraph endpoint implementation:
    # https://github.com/ag-ui-protocol/ag-ui/blob/main/integrations/langgraph/python/ag_ui_langgraph/endpoint.py
    # Praticamente fanno una roba strana, prendono l'istanza di base, e per ogni richiesta clonano l'agente...? 
    # Faccio la stessa cosa (copia e incolla e inietto il Context quando faccio la clonazione)

    accept_header = request.headers.get("accept")
    encoder = EventEncoder(accept=accept_header)

    client_state = input_data.state if isinstance(input_data.state, dict) else {}

    context_data = {
        **request_data,
        "category_id": client_state.get("category_id"),
    }

    try:
        context = map_conversation_context(context_data)
    except Exception as error:
        logger.exception("Failed to map conversation context")
        raise HTTPException(status_code=422, detail="Invalid conversation context") from error

    if input_data.thread_id:
        await store.touch(input_data.thread_id)

    async def event_generator():
        async with open_uniticket() as client:
            ctx = ConversationContext(uniticket=client, **context)

            request_agent = agent.for_request(ctx) # Clona agent e le assegna il context
            async for event in request_agent.run(input_data):
                yield encoder.encode(event)

    return StreamingResponse(event_generator(), media_type=encoder.get_content_type())


@app.get("/conversation/{thread_id}/messages")
async def conversation_messages(thread_id: str, session_cookie: str = Depends(require_session_cookie)):
    """I messaggi di una conversazione salvata, per il widget che la riprende. Chi può leggerla lo controlla Django."""
    return await saved_messages(thread_id)


async def saved_messages(thread_id: str) -> dict[str, Any]:
    snapshot = await agent.graph.aget_state({"configurable": {"thread_id": thread_id}})
    return {"messages": shown_messages((snapshot.values or {}).get("messages", []))}


# I vettori del catalogo restano tra una richiesta e l'altra. Un catalogo più lungo di così non è di uniTicket.
page_search = PageSearch()
catalog_adapter = TypeAdapter(Annotated[list[TicketCategory], Field(max_length=2000)])


def require_extension() -> None:
    """L'ingresso dell'estensione non ha un accesso: è spento, si accende solo per provarla sul proprio PC."""
    if os.getenv("EXTENSION_ENABLED", "") != "1":
        raise HTTPException(status_code=404)


@app.post("/extension/conversation", dependencies=[Depends(require_extension)])
async def run_agent_for_extension(input_data: RunAgentInput, request: Request):
    """Come /conversation, ma modulo e catalogo li manda l'estensione del browser e il cookie di uniTicket non serve."""
    request_data = await request.json()
    questions = PageQuestions()
    form, catalog = request_data.get("form_schema"), request_data.get("catalog")
    try:
        page = PageClient(FormSchema.model_validate(form) if form is not None else None,
                          catalog_adapter.validate_python(catalog) if catalog is not None else None, page_search, questions)
    except ValueError as error:
        logger.warning("Il modulo o il catalogo mandato dall'estensione non è valido: %s", error)
        raise HTTPException(status_code=422, detail="Invalid page data") from error
    if isinstance(request_data.get("user"), dict):
        request_data["user"] = with_taxpayer_data(request_data["user"])
    response = await answer(input_data, request, request_data, lambda: page)
    response.body_iterator = questions.stream(response.body_iterator)
    return response


@app.post("/extension/answer/{question_id}", dependencies=[Depends(require_extension)])
async def answer_from_page(question_id: str, answer: dict[str, Any]):
    """Quello che l'agente ha chiesto alla pagina, letto dall'estensione con la sessione dell'utente."""
    if not receive(question_id, answer):
        raise HTTPException(status_code=404)
    return {"ok": True}


class DocumentFile(BaseModel):
    name: str
    content: Base64Bytes


@app.post("/extension/document", dependencies=[Depends(require_extension)])
async def read_document_for_extension(file: DocumentFile):
    return StreamingResponse(document_answer(file.name, file.content), media_type="application/json")


@app.get("/extension/conversation/{thread_id}/messages", dependencies=[Depends(require_extension)])
async def conversation_messages_for_extension(thread_id: str):
    return await saved_messages(thread_id)


@app.get("/health")
def health():
    return {"status": "ok"}