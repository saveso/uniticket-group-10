"""Tool per compilare e validare il modulo aperto."""

import json
import re
from typing import Annotated, Any

import httpx
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command
from pydantic import Field

from ..client.context import ConversationContext
from ..forms.values import as_text, field_value, is_empty
from .shared import SHARED_TOOLS


# Controlla i dati raccolti con le regole di validazione di UniTicket, senza creare richieste.
@tool(parse_docstring=True)
async def validate_form(
    ticket_id: Annotated[int, Field(gt=0, strict=True)],
    data: dict[str, Any],
    runtime: ToolRuntime[ConversationContext],
) -> dict:
    """Controlla i dati raccolti per un modulo senza creare, inviare o modificare richieste.

    Usare questo tool dopo aver letto lo schema del modulo e raccolto i valori
    dall'utente. Accetta anche dati incompleti: restituisce i campi obbligatori mancanti
    e gli errori sui valori, così si può guidare l'utente a correggerli.
    I permessi sono verificati dall'API.

    Args:
        ticket_id: ID della TicketCategory scelta, non di una richiesta compilata.
        data: Valori raccolti finora, con l'ID del campo come chiave.
    """
    try:
        result = await runtime.context.uniticket.validate_form(ticket_id, data)
        return result.model_dump()
    except httpx.HTTPStatusError as error:
        return {"error": "Validazione non disponibile per questa categoria o sessione.",
                "status": error.response.status_code}
    except httpx.RequestError:
        return {"error": "Servizio UniTicket non raggiungibile.", "status": 503}
    except ValueError:
        return {"error": "La risposta della validazione non è valida.", "status": 502}


@tool(parse_docstring=True)
async def set_field(
    field_id: str | int,
    value: Any,
    runtime: ToolRuntime[ConversationContext],
    overwrite: bool = False,
) -> dict[str, Any]:
    """Aggiorna il valore di un campo nel form del ticket attualmente aperto senza inviare il ticket.

    Usa solo gli identificativi dei campi appartenenti al form aperto.

    Args:
        field_id: Identificativo del campo da aggiornare nel form aperto.
        value: Valore da assegnare al campo. Per choice e multiple_choice il value delle choices (per
            multiple_choice una lista), per date e ore uno dei formati di input_formats, per le caselle true o false,
            per i numeri le cifre con il punto per i decimali.
        overwrite: true solo se l'utente ha chiesto esplicitamente di cambiare un campo che nel modulo ha già un valore.
    """
    normalized_field_id = str(field_id)
    category_id = runtime.context.category_id

    if category_id is None:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": "Nessun form ticket è attualmente aperto.",
        }

    try:
        schema = await runtime.context.uniticket.get_form_schema(category_id)
    except ValueError as exc:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": str(exc),
        }
    except httpx.HTTPStatusError as exc:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": f"Impossibile leggere lo schema del form (HTTP {exc.response.status_code}).",
        }
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": f"Errore di comunicazione con UniTicket: {exc}",
        }

    editable_fields = {f.id: f for f in schema.fields if not f.disabled}
    if normalized_field_id not in editable_fields:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": (
                f"Il campo '{normalized_field_id}' non appartiene ai campi modificabili "
                f"del form aperto (categoria {category_id})."
            ),
            "available_fields": [
                {"id": f.id, "label": f.label, "type": f.type, "required": f.required}
                for f in editable_fields.values()
            ],
        }

    value, error = field_value(editable_fields[normalized_field_id], value)
    if error is not None:
        return {"ok": False, "field_id": normalized_field_id, **error}

    current_fields = runtime.state.get("form_fields") or {}
    in_form = current_fields.get(normalized_field_id)

    if not overwrite and not is_empty(in_form) and as_text(in_form) != as_text(value):
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "current_value": in_form,
            "error": (
                f"Il campo '{normalized_field_id}' ha già un valore nel modulo: {in_form!r}. Cambialo solo se "
                "l'utente te lo chiede esplicitamente: in quel caso richiama set_field con overwrite=true."
            ),
        }
    return Command(
        update={
            "form_fields": {normalized_field_id: value},
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        {
                            "ok": True,
                            "field_id": normalized_field_id,
                            "value": value,
                            "message": "Form fields successfully updated.",
                        }
                    ),
                    tool_call_id=runtime.tool_call_id,
                )
            ],
        }
    )


@tool(parse_docstring=True)
async def triage_handoff(runtime: ToolRuntime[ConversationContext]):
    """
    Passa all'agente di triage per cercare un nuovo form.
    """
    last_ai_message = runtime.state["messages"][-1]

    transfer_message = ToolMessage(
        content="Transferred to triage agent",
        tool_call_id=runtime.tool_call_id,
    )

    return Command(
        goto="state_sync",
        update={
            "current_agent" : "triage_agent",
            "messages": [last_ai_message, transfer_message],
        },
        graph=Command.PARENT,
    )


# Un "sì" o una richiesta di allegare: "si" da solo conta solo all'inizio o prima di una virgola o di un punto,
# per non confonderlo con "si trova"; "ti ho allegato un documento" non è una richiesta.
AGREES = re.compile(r"\bsì\b|^\s*si\b|\bsi[,.!]|\b(ok|okay|certo|va bene|d'accordo|procedi|fallo|"
                    r"allega(?:lo|la|li|le)?|allegarlo|allegala|alleghi(?:lo|la)?|yes|sure|go ahead|please do|"
                    r"attach(?: it)?)\b", re.IGNORECASE)


def user_agreed(messages) -> bool:
    """Se l'ultimo messaggio dell'utente dice sì o chiede di allegare."""
    last = next((message for message in reversed(messages or []) if isinstance(message, HumanMessage)), None)
    return bool(last and AGREES.search(last.text))


@tool(parse_docstring=True)
async def attach_document(field_id: str, runtime: ToolRuntime[ConversationContext]):
    """Allega il documento che l'utente ha dato in chat a un campo allegato del modulo aperto.

    Usalo solo se l'utente lo chiede o dice di sì alla proposta di allegarlo in quel campo, anche quando il documento
    non sembra il file che il campo chiede: la scelta è dell'utente. Il file lo mette
    nella pagina il widget: se non ci riesce, al messaggio dopo l'allegato risulta di nuovo mancante.

    Args:
        field_id: Identificativo del campo allegato (tipo file) del modulo aperto.
    """
    document = runtime.state.get("document")
    if not document:
        return {"ok": False, "field_id": field_id, "error": "L'utente non ha dato nessun documento in questa chat."}
    if not user_agreed(runtime.state.get("messages")):
        # la regola "mai senza chiedere" non dipende dal modello: senza un sì nell'ultimo messaggio non si allega
        return {"ok": False, "field_id": field_id,
                "error": "L'utente non ha ancora detto di allegarlo: chiediglielo, nominando il campo."}
    fields = (runtime.state.get("form_schema") or {}).get("fields") or []
    attachments = [item for item in fields if item.get("type") == "file" and not item.get("disabled")]
    if str(field_id) not in {item["id"] for item in attachments}:
        return {"ok": False, "field_id": field_id, "error": "Non è un campo allegato del modulo aperto.",
                "attachment_fields": [{"id": item["id"], "label": item.get("label")} for item in attachments]}
    result = {"ok": True, "field_id": str(field_id), "name": document["name"]}
    # Il nome segna il campo come riempito fino al messaggio dopo, quando il widget manda il valore vero della pagina.
    return Command(update={"form_fields": {str(field_id): document["name"]},
                           "messages": [ToolMessage(content=json.dumps(result), tool_call_id=runtime.tool_call_id)]})


form_filler_tools = [set_field, validate_form, attach_document, *SHARED_TOOLS, triage_handoff]
