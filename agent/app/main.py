"""FastAPI AG-UI backend for UniTicket."""

import logging

from ag_ui.core import RunAgentInput
from ag_ui.encoder import EventEncoder
from fastapi import Depends, FastAPI, HTTPException, Header, Request
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.memory import InMemorySaver

from .client.client import UniTicketClient
from .client.context import ConversationContext
from .ag_ui.mapper import map_conversation_context

from .graph import create_graph
from .ag_ui.agent import UniTicketAgent

logger = logging.getLogger(__name__)
# di default nel log escono solo i warning: così vediamo anche i verdetti del guardrail
logging.basicConfig(level=logging.WARNING)
logging.getLogger("app.guardrail").setLevel(logging.INFO)
# una riga per ogni risposta del modello: lunghezza del testo e tool chiamati (app/agents/answer.py)
logging.getLogger("app.agents.answer").setLevel(logging.INFO)
app = FastAPI(title="UniTicket assistant")

agent = UniTicketAgent(
    name="uniticket",
    graph=create_graph(checkpointer=InMemorySaver()),
    emit_raw_events=False,
    config={"recursion_limit": 12}, # <-- Quante iterazioni può fare l'agente per uno step, serve per evitare loop strani
)


# Un giorno farà dei controlli seri... forse
def require_session_cookie(cookie: str = Header(alias="Cookie")) -> str:
    if not cookie or not cookie.strip():
        raise HTTPException(status_code=401, detail="Session cookie required")
    return cookie


@app.post("/conversation")
async def run_agent(input_data: RunAgentInput, request: Request, session_cookie: str = Depends(require_session_cookie)):
    # Based on the official ag_ui_langgraph endpoint implementation:
    # https://github.com/ag-ui-protocol/ag-ui/blob/main/integrations/langgraph/python/ag_ui_langgraph/endpoint.py
    # Praticamente fanno una roba strana, prendono l'istanza di base, e per ogni richiesta clonano l'agente...? 
    # Faccio la stessa cosa (copia e incolla e inietto il Context quando faccio la clonazione)

    accept_header = request.headers.get("accept")
    encoder = EventEncoder(accept=accept_header)

    request_data = await request.json()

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

    async def event_generator():
        async with UniTicketClient(session_cookie=session_cookie) as client:
            ctx = ConversationContext(uniticket=client, **context)

            request_agent = agent.for_request(ctx) # Clona agent e le assegna il context
            async for event in request_agent.run(input_data):
                yield encoder.encode(event)

    return StreamingResponse(event_generator(), media_type=encoder.get_content_type())


@app.get("/health")
def health():
    return {"status": "ok"}