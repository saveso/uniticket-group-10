"""Tool per cercare e proporre le tipologie di richiesta."""

import logging
from asyncio import to_thread
from collections.abc import Collection
from dataclasses import replace
from time import perf_counter
from typing import Annotated, Any

import httpx
from langchain_core.tools import ToolException, tool
from langgraph.prebuilt import ToolRuntime
from pydantic import Field

from ..agents.departments import departments_in
from ..client.api import TicketCategory, UniTicketAPI
from ..client.context import ConversationContext
from ..conversation import department_asked, not_found_before, questions_asked
from ..decision import Action, Decision, stop_asking
from ..decision.department import decide_for, depends_on_department, forms_of_others, own_form
from ..decision.jev import jev
from .shared import SHARED_TOOLS, hand_off


logger = logging.getLogger(__name__)

decision_model = jev
# Quello che l'assistente legge di una categoria decisa: URL e visibilità restano nel catalogo.
CANDIDATE_FIELDS = {"id", "name", "description", "structure_id", "structure_name"}
# Il modulo per scrivere all'Ufficio Relazioni con il Pubblico, per chi non ha trovato quello che cerca. Si riconosce
# dall'indirizzo, che è lo stesso sul sito e nella copia locale: l'ID no, l'estensione se lo calcola.
GENERAL_CONTACT = "/urp/richieste-urp/"
# I dipartimenti che hanno un modulo per qualunque richiesta: chi è di lì chiede a loro, non all'URP. Quello del DeMaCS è
# solo per gli studenti.
DEPARTMENT_CONTACT = {"DIAm": "/diam/richiesta-generica/",
                      "DeMaCS": "/demacs/richiesta-di-informazionisupporto-per-studenti/"}
ONLY_STUDENTS = {"DeMaCS"}


# Recupera il modulo della categoria scelta e restituisce i dati che l'agente può leggere.
@tool(parse_docstring=True)
async def get_form_schema(
    ticket_id: Annotated[int, Field(gt=0, strict=True)],
    runtime: ToolRuntime[ConversationContext],
) -> dict:
    """Legge campi, obbligatorietà e regole del modulo senza compilare o creare richieste.

    Usare questo tool quando servono i campi di una categoria individuata dalla ricerca.
    I permessi sono verificati dall'API.

    Args:
        ticket_id: ID della TicketCategory scelta, non di una richiesta compilata.
    """
    try:
        schema = await runtime.context.uniticket.get_form_schema(ticket_id)
        # Conserva anche vincoli e colonne delle tabelle, senza aggiungere valori assenti.
        return schema.model_dump(exclude_unset=True)
    except httpx.HTTPStatusError as error:
        return {"error": "Schema non disponibile per questa categoria o sessione.",
                "status": error.response.status_code}
    except httpx.RequestError:
        return {"error": "Servizio UniTicket non raggiungibile.", "status": 503}
    except ValueError:
        return {"error": "La risposta dello schema non è valida.", "status": 502}


async def where_to_ask(uniticket: UniTicketAPI, discarded: Collection[int], department: str | None,
                       is_employee: bool) -> tuple[TicketCategory, dict[str, Any]] | None:
    """Il modulo generale del dipartimento, o se non c'è quello dell'URP, con quello che il modello deve sapere.

    None se l'utente non può aprirli, li ha già scartati o il catalogo non risponde.
    """
    try:
        catalog = await uniticket.get_ticket_categories()
    except (httpx.HTTPError, ValueError):
        logger.warning("Il catalogo per il modulo dell'URP o del dipartimento non ha risposto", exc_info=True)
        return None
    places = [(GENERAL_CONTACT, {"general_contact": True})]
    if department in DEPARTMENT_CONTACT and not (is_employee and department in ONLY_STUDENTS):
        places.insert(0, (DEPARTMENT_CONTACT[department], {"department_contact": department}))
    return next(((category, about) for address, about in places for category in catalog
                 if category.url.endswith(address) and category.id not in discarded), None)


@tool(parse_docstring=True)
async def find_ticket_categories(
    query: str,
    runtime: ToolRuntime[ConversationContext],
    excluded_category_ids: list[int] | None = None,
) -> dict:
    """Cerca nel catalogo le categorie adatte alla richiesta e decide cosa farne: proporle, chiedere un chiarimento o dire che nessuna va bene.

    Args:
        query: La richiesta dell'utente con le sue parole, completa di quello che ha detto nei messaggi precedenti.
        excluded_category_ids: ID delle categorie da non considerare, per esempio quelle che l'utente ha già scartato.
    """
    # I candidati vanno a Jev nell'ordine della ricerca, senza passare dall'LLM.
    started = perf_counter()
    try:
        candidates = await runtime.context.uniticket.search_ticket_categories(
            query, excluded_category_ids=excluded_category_ids or None)
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("La ricerca delle categorie non è riuscita", exc_info=True)
        raise ToolException("La ricerca nel catalogo non ha risposto. Non riprovare adesso e non dire che il servizio "
                            "non esiste: di' all'utente che la ricerca non funziona e di riprovare tra poco.") from error
    searched = perf_counter()
    messages = (runtime.state or {}).get("messages", [])
    said = departments_in(query)
    decision = await to_thread(decide_for, decision_model, query, candidates, said[0] if len(said) == 1 else None)
    # Dopo una domanda non se ne fa un'altra se resta più probabile che non ci sia nulla.
    decision = stop_asking(decision, questions_asked(messages))
    # quello che il modello deve sapere oltre alle categorie
    about: dict[str, Any] = {}
    if depends_on_department(decision) and len(said) < 2:
        # Le card sarebbero di alcuni dipartimenti a caso. Se l'utente ha detto il suo, lì il modulo non c'è; se no vale
        # quello ricordato. Altrimenti si chiede, una volta sola: chi non risponde vede le card trovate.
        known = said or runtime.context.user.departments
        department = known[0] if len(known) == 1 else None
        own = None if said or not department else await to_thread(own_form, decision_model, query, candidates, department)
        if own:
            decision, about = own, {"remembered_department": department}
        elif not department_asked(messages, department):
            decision, about = Decision(Action.ASK), {"ask_department": True}
            if department:
                about["department_without_form"] = department
    if len(said) == 1 and (others := forms_of_others(decision, said[0])):
        # Le card restano, perché può servirgli proprio quella di un altro, ma il modello deve sapere che la sua non c'è.
        decision, about = others, {"department_without_form": said[0]}
    if decision.action == Action.NO_MATCH and not excluded_category_ids and not not_found_before(messages):
        # Può esserci con un altro nome: prima di arrendersi si chiede all'utente di spiegarsi meglio, una volta sola.
        decision, about = Decision(Action.ASK), {"nothing_found": True}
    elif decision.action == Action.NO_MATCH or "department_without_form" in about:
        # Il modulo non c'è, o non c'è nel suo dipartimento: in fondo gli si mostra dove chiedere.
        department = about.get("department_without_form") or (said[0] if len(said) == 1 else None)
        if contact := await where_to_ask(runtime.context.uniticket, excluded_category_ids or (), department,
                                         runtime.context.user.is_employee):
            decision = replace(decision, categories=[*decision.categories, contact[0]])
            about |= contact[1]
    logger.info("Ricerca: %d moduli in %.2f s, decisione in %.2f s: %s %s%s", len(candidates), searched - started,
                perf_counter() - searched, decision.action, [category.id for category in decision.categories],
                "".join(f" {name}" for name in about))
    return {
        "action": decision.action,
        "categories": [category.model_dump(include=CANDIDATE_FIELDS) for category in decision.categories],
        **about,
    }


@tool
async def suggest_tickets(
    ticket_ids: list[int],
    runtime: ToolRuntime[ConversationContext],
) -> dict:
    """Display selected ticket categories as clickable cards.

    The graph calls it with the categories decided by find_ticket_categories:
    the assistant never calls it. Ticket titles, structures, and URLs are loaded
    from the authorized catalog.
    """
    try:
        catalog = await runtime.context.uniticket.get_ticket_categories()
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Il catalogo per le card non ha risposto", exc_info=True)
        raise ToolException("Le card non si possono mostrare adesso. Di' all'utente quali categorie hai trovato, con il "
                            "loro nome, e di riprovare tra poco per aprirle.") from error
    categories = {category.id: category for category in catalog}
    return {"tickets": [
        {
            "category_id": categories[ticket_id].id,
            "title": categories[ticket_id].name,
            "structure_name": categories[ticket_id].structure_name,
            "url": categories[ticket_id].url,
        }
        for ticket_id in ticket_ids if ticket_id in categories
    ]}


@tool(parse_docstring=True)
async def form_filling_handoff(runtime: ToolRuntime[ConversationContext]):
    """
    Passa all'agente di form filling per fillare il form.
    """
    if runtime.context.category_id is None:
        return "Handoff failed: no form has been selected."

    return hand_off(runtime, "form_filler_agent", "Transferred to form filling agent")


# Come in shared.py: un ToolException diventa il risultato del tool, invece di chiudere il turno con un errore.
find_ticket_categories.handle_tool_error = True
suggest_tickets.handle_tool_error = True

# Il grafo chiama suggest_tickets per mostrare le schede. get_form_schema non è tra i tool: lo usa il nodo di
# sincronizzazione per leggere lo schema del modulo aperto, e al triage non serve.
triage_tools = [find_ticket_categories, *SHARED_TOOLS, form_filling_handoff]
