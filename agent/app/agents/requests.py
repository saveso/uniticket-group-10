"""Quando l'utente chiede delle richieste che ha già inviato, le legge il codice prima che il modello risponda.

Lasciato libero di scegliere, il modello a volte rispondeva senza chiamare il tool e si inventava tutto: richieste,
stati, risposte dell'ufficio e link. Se la domanda è su quelle richieste lo dice Jev, che guarda il senso della frase.
"""

import logging
import re
from asyncio import to_thread
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from ..guardrail.jev import jev_requests
from ..privacy import PersonalData
from ..tools.tickets import list_my_tickets

logger = logging.getLogger(__name__)

# Meglio una lettura di troppo, che costa una chiamata a uniTicket, di una risposta inventata. Sulle frasi di prova le
# domande sulle richieste inviate partono da 0,47 e le altre non superano 0,26: la soglia sta in mezzo.
READ_FROM = 0.35

_REQUEST = r"(?:richiest[ae]|domand[ae]|tickets?|pratic(?:a|he)|segnalazion[ei])\b"
_SENT = r"(?:inviat|mandat|apert|chius|fatt|precedent|accettat|approvat|rifiutat|respint)\w*"
# Le parole più comuni, solo per quando Jev non risponde: da sole lasciavano passare "quali richieste mie ci sono?".
# Restano fuori le frasi che spiegano un bisogno nuovo: "la mia richiesta riguarda…", "la mia richiesta è un certificato".
ASKS_ABOUT_REQUESTS = re.compile("|".join((
    r"\b(?:mi[ao]|mie|miei|nostr[aeio])\s+(?:\w+\s+)?" + _REQUEST + r"(?!\s+(?:riguarda|sarebbe|è\s+(?!stat|in\b|chius|apert)))",
    _REQUEST + r"\s+(?:\w+\s+){0,3}" + _SENT,
    r"\b" + _SENT + r"\s+(?:\w+\s+){0,2}" + _REQUEST,
    r"\b(?:stato|esito)\s+(?:di|del|dell[ae]|dei)\s+(?:\w+\s+){0,2}" + _REQUEST,
    r"\ba che punto\b", r"\bnovità\b", r"\bnotizie\s+(?:di|del|dell[ae]|dei|sull[ae]|sul)\s+(?:\w+\s+){0,2}" + _REQUEST,
    r"\bquando\s+(?:mi\s+)?rispond\w+",
    r"\b(?:hanno|ha|avete)\s+(?:\w+\s+)?(?:risposto|chiuso|preso in carico|accettato|rifiutato)\b",
    r"\bmy\s+(?:\w+\s+)?(?:requests?|tickets?)\b(?!\s+(?:is\s+(?:about|for|to)|concerns)\b)",
    r"\b(?:any|some)\s+(?:news|updates?)\b", r"\b(?:have|has|did)\s+(?:\w+\s+){1,3}(?:replied|reply|answered|answer)\b",
)), re.IGNORECASE)


async def asks_about_requests(text: str) -> bool:
    """Se l'utente chiede delle richieste che ha già inviato: lo stima Jev, o le parole se Jev non risponde."""
    if not text.strip():
        return False
    try:
        score = (await to_thread(jev_requests.scores, text))["richieste_inviate"]
    except Exception as error:  # qualunque guasto: la conversazione non deve cadere
        logger.warning("Richieste già inviate: Jev non risponde (%s), guardiamo le parole", type(error).__name__)
        return bool(ASKS_ABOUT_REQUESTS.search(text))
    logger.info("Richieste già inviate: %.2f", score)
    return score >= READ_FROM


async def read_requests(messages: list[AnyMessage], user=None) -> AIMessage | None:
    """La chiamata a list_my_tickets, se il turno comincia adesso con una domanda sulle richieste già inviate."""
    if not messages or not isinstance(messages[-1], HumanMessage):
        return None
    if not await asks_about_requests(PersonalData(user).hide(messages[-1].text)):
        return None
    call = {"name": list_my_tickets.name, "args": {}, "id": f"call_{uuid4().hex}", "type": "tool_call"}
    return AIMessage(content="", id=str(uuid4()), tool_calls=[call])


class ReadRequests(AgentMiddleware):
    """Lo stesso per gli agenti fatti con create_agent: la prima risposta del turno è la chiamata, senza il modello."""

    async def awrap_model_call(self, request, handler):
        user = getattr(request.runtime.context, "user", None)
        return await read_requests(request.messages, user) or await handler(request)
