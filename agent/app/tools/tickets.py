"""Tool per leggere le richieste che l'utente ha già inviato: solo le sue, solo in lettura."""

from collections.abc import Awaitable
from typing import Any

import httpx
from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime

from ..client.context import ConversationContext


async def _read(call: Awaitable[dict[str, Any]]) -> dict[str, Any]:
    """Il risultato dell'API, o un errore che il modello può spiegare all'utente senza dettagli interni."""
    try:
        return await call
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            return {"error": "L'utente non ha una richiesta con questo codice.", "status": 404}
        return {"error": "Le richieste dell'utente non sono disponibili ora.", "status": error.response.status_code}
    except httpx.RequestError:
        return {"error": "Servizio UniTicket non raggiungibile.", "status": 503}
    except ValueError:
        return {"error": "La risposta di UniTicket non è valida.", "status": 502}


@tool(parse_docstring=True)
async def list_my_tickets(runtime: ToolRuntime[ConversationContext], only_open: bool = False) -> dict:
    """Elenca le richieste che l'utente ha già inviato, dalla più recente: stato, modulo, ultima risposta dell'ufficio e, se chiuse, il motivo.

    Usare quando l'utente chiede delle sue richieste già inviate: a che punto sono, se gli hanno
    risposto, perché sono state chiuse. Non serve per cercare un modulo da compilare.
    Un messaggio dell'ufficio che finisce con […] è tagliato: prima di rispondere leggilo intero con get_my_ticket,
    perché alla fine può esserci cosa fare o una scadenza.

    Args:
        only_open: True per avere solo le richieste non ancora chiuse.
    """
    return await _read(runtime.context.uniticket.get_user_tickets(open_only=only_open))


@tool(parse_docstring=True)
async def get_my_ticket(code: str, runtime: ToolRuntime[ConversationContext]) -> dict:
    """Legge una richiesta già inviata dall'utente, con la descrizione e gli ultimi messaggi tra l'utente e l'ufficio.

    Usare quando serve il testo completo di una risposta dell'ufficio o la conversazione di una richiesta. Se anche qui un
    messaggio finisce con […], di' all'utente che continua nella pagina della richiesta.
    A una richiesta chiusa l'utente non può più rispondere e, se l'ha chiusa l'ufficio, non può riaprirla: non dirgli di
    farlo. Se gli serve ancora, digli di inviarne una nuova dello stesso tipo.

    Args:
        code: Il codice della richiesta, come lo dà list_my_tickets.
    """
    return await _read(runtime.context.uniticket.get_user_ticket(code))


TICKET_TOOLS = (list_my_tickets, get_my_ticket)
