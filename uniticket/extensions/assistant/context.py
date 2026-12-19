"""I dati dell'utente che Django manda all'agente insieme a ogni messaggio.

Ogni dato è a sé: se ne manca uno, o non si legge, resta vuoto solo quello. Un utente senza matricola, come un
esterno o un account locale, ha comunque nome, cognome ed email.
"""

import logging

from .fiscal_code import decode_taxpayer_id

from uni_ticket.settings import (
    EMPLOYEE_ATTRIBUTE_NAME,
    USER_ATTRIBUTE_NAME,
)

logger = logging.getLogger(__name__)


def _get_identifier(user) -> tuple[int | None, bool]:
    """La matricola e se è da dipendente: prima quella da dipendente, poi quella da studente; None se non c'è."""
    for attribute, is_employee in ((EMPLOYEE_ATTRIBUTE_NAME, True), (USER_ATTRIBUTE_NAME, False)):
        identifier = getattr(user, attribute, None)
        if not identifier:
            continue
        try:
            return int(identifier), is_employee
        except (TypeError, ValueError):
            logger.warning("Matricola non numerica in %s: la lasciamo fuori dal contesto", attribute)
    return None, False


def _memory(user) -> dict | None:
    """La memoria dell'utente per l'agente; None per un utente che non è nel database."""
    if not getattr(user, "pk", None):
        return None
    from .memory import memory_context  # importa i modelli solo quando serve

    return memory_context(user)


def get_user_context(request) -> dict:
    """Nome, cognome, email, matricola e dati del codice fiscale dell'utente; vuoto se non c'è un utente."""
    user = getattr(request, "user", None)
    if user is None:
        return {}
    identifier, is_employee = _get_identifier(user)
    return {
        "first_name": getattr(user, "first_name", "") or "",
        "last_name": getattr(user, "last_name", "") or "",
        "email": getattr(user, "email", "") or "",
        "taxpayer_data": decode_taxpayer_id(getattr(user, "taxpayer_id", "") or ""),
        "identifier": identifier,
        "is_employee": is_employee,
        # i dati che l'utente ha chiesto di ricordare, solo se la memoria è accesa
        "memory": _memory(user),
    }
