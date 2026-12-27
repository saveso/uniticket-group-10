"""Cosa dice la conversazione delle ricerche già fatte: le categorie decise e le domande fatte.

Ogni risultato di find_ticket_categories resta nella conversazione come messaggio del tool, con l'azione
decisa e le categorie: da quei messaggi si ricava tutto il resto.
"""

import json

from langchain_core.messages import AnyMessage, ToolMessage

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
    """Quante domande sono state fatte per la richiesta in corso, senza quella sul dipartimento: quella non dice se le
    categorie trovate vanno bene, quindi non conta per smettere di chiedere."""
    return sum(not result.get("ask_department") for result in open_questions(messages))


def department_asked(messages: list[AnyMessage], department: str | None = None) -> bool:
    """Se per questa richiesta si è già chiesto il dipartimento o, se si sa qual è, già detto che lì il modulo non c'è."""
    return any(result.get("ask_department") and result.get("department_without_form") == department
               for result in open_questions(messages))
