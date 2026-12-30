"""Cosa dice la conversazione delle ricerche già fatte: le categorie decise e le domande fatte.

Ogni risultato di find_ticket_categories resta nella conversazione come messaggio del tool, con l'azione
decisa e le categorie: da quei messaggi si ricava tutto il resto.
"""

import json

from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage

from .decision import Action

# Il tool del triage che cerca e decide.
FIND_TOOL = "find_ticket_categories"


def find_result(message: AnyMessage) -> dict | None:
    """Il risultato di find_ticket_categories, se il messaggio lo è e la ricerca è riuscita."""
    if isinstance(message, ToolMessage) and message.name == FIND_TOOL and message.status == "success":
        return json.loads(message.content)
    return None


def open_questions(messages: list[AnyMessage]) -> list[dict]:
    """Le domande (ASK) fatte per la richiesta in corso: una proposta o un "non c'è" la chiudono."""
    # shortcut: conta dall'ultima proposta, non per argomento: chi cambia richiesta dopo una domanda riparte
    # con una domanda già contata. Da rivedere se capita spesso.
    asked: list[dict] = []
    for message in messages:
        result = find_result(message) or {}
        if result.get("action") == Action.ASK:
            asked.append(result)
        elif result.get("action") in (Action.PROPOSE, Action.NO_MATCH):
            asked = []
    return asked


def questions_asked(messages: list[AnyMessage]) -> int:
    """Quante domande sono state fatte per la richiesta in corso, senza quelle fatte senza mostrare categorie (il
    dipartimento, o di spiegarsi meglio): non dicono se quelle trovate vanno bene, quindi non contano per smettere."""
    return sum(not (result.get("ask_department") or result.get("nothing_found")) for result in open_questions(messages))


def not_found_before(messages: list[AnyMessage]) -> bool:
    """Se per un messaggio prima di questo si era già cercato, e l'ultima volta non c'era un modulo da proporre.

    L'utente ha quindi già risposto a una domanda: se non si trova ancora niente, il modulo non c'è.
    """
    this_one = max((i for i, message in enumerate(messages) if isinstance(message, HumanMessage)), default=0)
    actions: list[str] = []
    for message in reversed(messages[:this_one]):
        if isinstance(message, HumanMessage) and actions:
            break
        if (result := find_result(message)) is not None:
            actions.append(result["action"])
    return any(action != Action.PROPOSE for action in actions)


def department_asked(messages: list[AnyMessage], department: str | None = None) -> bool:
    """Se per questa richiesta si è già chiesto il dipartimento o, se si sa qual è, già detto che lì il modulo non c'è."""
    return any(result.get("ask_department") and result.get("department_without_form") == department
               for result in open_questions(messages))
