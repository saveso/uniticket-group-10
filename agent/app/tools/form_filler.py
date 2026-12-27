"""Tool per compilare il modulo aperto e allegarci il documento dato in chat."""

import json
import re
from typing import Any, Literal

import httpx
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command
from pydantic import ValidationError

from ..client.api import FormSchema
from ..client.context import ConversationContext
from ..forms.memory import MEMORY_KEYS, done_in_turn, whole_address
from ..forms.tables import MAX_ROWS, beyond_last_row, form_with_rows
from ..forms.values import as_text, asks_fiscal_code, field_value, fiscal_code, is_empty, valid_fiscal_code
from ..privacy import PLACEHOLDER
from .shared import SHARED_TOOLS, hand_off


async def open_form_schema(runtime: ToolRuntime[ConversationContext]) -> FormSchema:
    """Lo schema del modulo aperto: quello già letto all'inizio del turno, oppure di nuovo da uniTicket.

    Il grafo legge lo schema a ogni turno e lo mette nello state: rileggerlo per ogni campo voleva dire una chiamata
    a uniTicket per ogni set_field, e ognuna ricontrolla i permessi su tutte le tipologie.
    """
    category_id = runtime.context.category_id
    known = (runtime.state or {}).get("form_schema")
    if isinstance(known, dict) and known.get("category_id") == category_id and "fields" in known:
        try:
            return FormSchema.model_validate(known)
        except ValidationError:
            pass  # uno schema nello state che non torna: lo rileggiamo
    return await runtime.context.uniticket.get_form_schema(category_id)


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
        schema = await open_form_schema(runtime)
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

    if normalized_field_id not in {f.id for f in schema.fields}:
        # può essere la cella di una riga che nello schema non c'è
        schema = form_with_rows(schema, {normalized_field_id: "…"})
        if any(f.id == normalized_field_id and beyond_last_row(f) for f in schema.fields):
            return {"ok": False, "field_id": normalized_field_id,
                    "error": f"In una tabella puoi scrivere al massimo {MAX_ROWS} righe: le altre le aggiunge l'utente."}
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

    if unknown := PLACEHOLDER.search(str(value)):
        # quelli veri il codice li ha già sostituiti (privacy.py): questo il modello se l'è inventato
        return {"ok": False, "field_id": normalized_field_id,
                "error": f"{unknown.group()} non esiste: questo dato non ce l'hai, chiedilo all'utente."}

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
    result = {
        "ok": True,
        # il widget scrive solo se è ancora aperto questo modulo: intanto l'utente può averne aperto un altro
        "category_id": category_id,
        "field_id": normalized_field_id,
        "value": value,
        "message": "Form fields successfully updated.",
    }
    if asks_fiscal_code(editable_fields[normalized_field_id]) and value and not valid_fiscal_code(value):
        # è un valore dell'utente e resta nel campo, ma uniTicket o l'ufficio lo rifiuterebbero: va detto subito
        result["warning"] = (f"{value!r} non è un codice fiscale valido. Dillo all'utente e chiedigli di controllarlo; "
                             "non dire che il codice è a posto.")
    return Command(
        update={
            "form_fields": {normalized_field_id: value},
            "messages": [
                ToolMessage(
                    content=json.dumps(result),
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
    # è l'ultima cosa che il triage legge: con "Transferred to triage agent" metà delle volte chiedeva "cosa ti serve?"
    return hand_off(runtime, "triage_agent", "Ora rispondi tu all'ultimo messaggio dell'utente. Se dice di cosa ha bisogno, "
                    "chiama subito find_ticket_categories; altrimenti chiediglielo.")


# "Non allegarlo", "lo allego io", "don't attach it": l'utente non vuole che il documento finisca nel modulo.
# "Ti ho allegato un documento" o "non ho allegato niente" non sono un no.
REFUSES = re.compile(r"\bnon\s+(?:(?:lo|la|li|le)\s+)?(?:alleg|caric)\w*"
                     r"|\b(?:lo|la|li|le)\s+(?:allego|aggiungo|carico)\s+io\b"
                     r"|\bio\s+(?:lo|la|li|le)\s+(?:allego|aggiungo|carico)\b"
                     r"|\b(?:don'?t|do not)\s+attach|\bI(?:'ll| will)\s+(?:attach|add|upload)\s+it\b", re.IGNORECASE)
NO = re.compile(r"^\W*no\b", re.IGNORECASE)
PROPOSAL = re.compile(r"(?:alleg|attach)[^.!?]*\?", re.IGNORECASE)


def user_refused(messages) -> bool:
    """Se l'ultimo messaggio dell'utente dice di non allegare, o dice no alla proposta di allegare."""
    messages = list(messages or [])
    last = next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), None)
    if last is None:
        return False
    text = messages[last].text
    if REFUSES.search(text):
        return True
    asked = next((m for m in reversed(messages[:last]) if isinstance(m, AIMessage) and m.text.strip()), None)
    return bool(NO.match(text) and asked and PROPOSAL.search(asked.text))


@tool(parse_docstring=True)
async def attach_document(field_id: str, runtime: ToolRuntime[ConversationContext]):
    """Allega il documento che l'utente ha dato in chat a un campo allegato del modulo aperto.

    Se il documento è chiaramente il file che il campo chiede, usalo subito, senza chiedere, e dillo nella risposta
    nominando il campo; se non ne sei sicuro, chiedi prima all'utente. Usalo anche quando è l'utente a chiederlo, pure
    se il documento non sembra il file che il campo chiede: la scelta è dell'utente. Mai se l'utente ha detto di non
    allegarlo. Il file lo mette nella pagina il widget: se non ci riesce, al messaggio dopo l'allegato risulta di nuovo
    mancante.

    Args:
        field_id: Identificativo del campo allegato (tipo file) del modulo aperto.
    """
    document = runtime.state.get("document")
    if not document:
        return {"ok": False, "field_id": field_id, "error": "L'utente non ha dato nessun documento in questa chat."}
    if user_refused(runtime.state.get("messages")):
        # un no dell'utente non dipende dal modello: se l'ultimo messaggio dice di non allegarlo, non si allega
        return {"ok": False, "field_id": field_id,
                "error": "L'utente ha detto di non allegarlo: lo aggiunge dalla pagina, se vuole."}
    fields = (runtime.state.get("form_schema") or {}).get("fields") or []
    attachments = [item for item in fields if item.get("type") == "file" and not item.get("disabled")]
    if str(field_id) not in {item["id"] for item in attachments}:
        return {"ok": False, "field_id": field_id, "error": "Non è un campo allegato del modulo aperto.",
                "attachment_fields": [{"id": item["id"], "label": item.get("label")} for item in attachments]}
    result = {"ok": True, "category_id": runtime.context.category_id, "field_id": str(field_id), "name": document["name"]}
    # Il nome segna il campo come riempito fino al messaggio dopo, quando il widget manda il valore vero della pagina.
    return Command(update={"form_fields": {str(field_id): document["name"]},
                           "messages": [ToolMessage(content=json.dumps(result), tool_call_id=runtime.tool_call_id)]})


# La validazione la fa lo stato del modulo (ShowProgress), non un tool: il modello non la chiamava mai.
# La memoria: il sì che la accende; le chiavi sono in forms/memory.py, con il riconoscimento dei campi.
MAX_REMEMBERED = 300
# "Sì", "sì, ricordali", "ok", "va bene", "certo", "yes": la risposta alla domanda se ricordare i dati
YES = re.compile(r"^\W*(s[iì]\b|yes\b|ok\b|okay\b|va bene\b|certo\b|d'accordo\b|ricorda)", re.IGNORECASE)


def last_user_text(messages) -> str:
    return next((message.text for message in reversed(list(messages or [])) if isinstance(message, HumanMessage)), "")


def turned_on_in_turn(messages) -> bool:
    """Se in questo turno, dopo l'ultimo messaggio dell'utente, set_memory ha acceso la memoria."""
    switched = done_in_turn(messages, "set_memory")
    return bool(switched) and switched[-1].get("enabled") is True


def turning_on_now(messages) -> bool:
    """Se il modello sta accendendo la memoria nello stesso passo, dopo un sì dell'utente.

    Il modello chiama spesso set_memory e remember insieme: quando remember gira, il risultato di set_memory non è
    ancora nella conversazione. Conta la chiamata, ma solo se l'ultimo messaggio dell'utente è un sì.
    """
    messages = list(messages or [])
    if not YES.match(last_user_text(messages)):
        return False
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return False
        if isinstance(message, AIMessage) and any(
                call["name"] == "set_memory" and call.get("args", {}).get("enabled") is True
                for call in message.tool_calls):
            return True
    return False


def memory_on(runtime: ToolRuntime[ConversationContext]) -> bool:
    """La memoria è accesa: lo era all'inizio del turno, oppure l'utente l'ha appena accesa."""
    memory = runtime.context.user.memory
    messages = (runtime.state or {}).get("messages")
    return bool(memory and memory.enabled) or turned_on_in_turn(messages) or turning_on_now(messages)


@tool(parse_docstring=True)
async def set_memory(enabled: bool, runtime: ToolRuntime[ConversationContext]) -> dict:
    """Accende o spegne la memoria dell'assistente quando l'utente risponde alla domanda se ricordare i suoi dati.

    Il widget salva la scelta; l'utente la cambia quando vuole dalle impostazioni della chat.

    Args:
        enabled: true se l'utente ha detto di sì, false se ha detto di no.
    """
    if enabled and not YES.match(last_user_text((runtime.state or {}).get("messages"))):
        # un sì non dipende dal modello: senza un sì nell'ultimo messaggio la memoria resta spenta
        return {"ok": False, "error": "L'utente non ha detto di sì: la memoria resta spenta."}
    return {"ok": True, "enabled": enabled}


@tool(parse_docstring=True)
async def remember(key: Literal[MEMORY_KEYS], value: str, runtime: ToolRuntime[ConversationContext]) -> dict:
    """Ricorda un dato dell'utente per i prossimi moduli. Solo a memoria accesa e solo i dati dell'utente.

    Args:
        key: Quale dato: cellulare, email_personale, indirizzo (di residenza), corso (di studio), dipartimento,
            carriera_precedente, matricola, codice_fiscale, data_di_nascita, luogo_di_nascita, struttura_di_afferenza
            (per il personale) o qualifica (o ruolo).
        value: Il valore come l'ha dato l'utente.
    """
    if not memory_on(runtime):
        return {"ok": False, "key": key, "error": "La memoria è spenta: non ricordare niente."}
    value = " ".join(str(value).split())[:MAX_REMEMBERED]
    if not value or PLACEHOLDER.search(value):
        return {"ok": False, "key": key, "error": "Il valore è vuoto o non esiste."}
    if key == "indirizzo":
        state = runtime.state or {}
        value = whole_address(state.get("form_schema"), state.get("form_fields"), value)[:MAX_REMEMBERED]
    if key == "codice_fiscale":
        if not valid_fiscal_code(value):
            # Django lo rifiuterebbe: lo sappiamo subito, e il modello non dice di averlo ricordato
            return {"ok": False, "key": key, "error": (f"{value!r} non è un codice fiscale valido: non l'ho ricordato. "
                                                       "Dillo all'utente e chiedigli di controllarlo.")}
        value = fiscal_code(value)
    return {"ok": True, "key": key, "value": value}


form_filler_tools = [set_field, attach_document, remember, set_memory, *SHARED_TOOLS, triage_handoff]
