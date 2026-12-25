"""uniTicket come lo vede l'estensione del browser: i dati letti dalla pagina, senza sessione e senza chiamate a uniTicket.

Il cookie dell'utente resta nel browser: l'estensione manda il modulo aperto insieme a ogni messaggio.
"""

import re
from typing import Any

from ..forms.values import field_value, is_empty
from .api import (FieldValidationError, FormField, FormSchema, FormValidationResult, Structure, TicketCategory,
                  UniTicketAPI)

EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# Quello che l'utente aggiunge nella pagina, o che non vede: qui non si controlla.
NOT_CHECKED = ("file", "array", "hidden")


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _problem(field: FormField, value: Any) -> str | None:
    """Cosa non va in un valore, con i vincoli che la pagina dichiara. uniTicket ricontrolla tutto all'invio."""
    _, error = field_value(field, value)
    if error is not None:
        return error["error"]
    limits = field.constraints
    if isinstance(value, str):
        longest, shortest = limits.get("max_length"), limits.get("min_length")
        if isinstance(longest, int) and len(value) > longest:
            return f"Al massimo {longest} caratteri: ora sono {len(value)}."
        if isinstance(shortest, int) and len(value) < shortest:
            return f"Almeno {shortest} caratteri: ora sono {len(value)}."
    if field.type == "email" and not EMAIL.fullmatch(str(value).strip()):
        return "Non è un indirizzo email valido."
    if field.type in ("integer", "number") and (number := _number(value)) is not None:
        lowest, highest = _number(limits.get("min_value")), _number(limits.get("max_value"))
        if lowest is not None and number < lowest:
            return f"Il valore minimo è {limits['min_value']}."
        if highest is not None and number > highest:
            return f"Il valore massimo è {limits['max_value']}."
    return None


class PageClient(UniTicketAPI):
    """Risponde con il modulo aperto nella pagina. Quello che la pagina non dice è un ValueError, che i tool spiegano."""

    def __init__(self, form: FormSchema | None = None):
        self._form = form

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None

    async def get_form_schema(self, ticket_id: int) -> FormSchema:
        if self._form is None or self._form.category_id != ticket_id:
            raise ValueError("L'estensione non ha mandato questo modulo")
        return self._form

    async def validate_form(self, category_id: int, data: dict[str, Any]) -> FormValidationResult:
        schema = await self.get_form_schema(category_id)
        missing, errors = [], []
        for field in schema.fields:
            if field.disabled or field.type in NOT_CHECKED:
                continue
            value = data.get(field.id)
            if is_empty(value):
                if field.required:
                    missing.append(field.id)
            elif (message := _problem(field, value)) is not None:
                errors.append(FieldValidationError(field=field.id, code="invalid", message=message))
        return FormValidationResult(valid=not missing and not errors, missing_fields=missing, errors=errors)

    # shortcut: il catalogo e le richieste già inviate arrivano con il prossimo passo del prototipo
    async def get_structures(self) -> list[Structure]:
        raise ValueError("L'estensione non legge ancora il catalogo")

    async def get_ticket_categories(self) -> list[TicketCategory]:
        raise ValueError("L'estensione non legge ancora il catalogo")

    async def search_ticket_categories(self, query: str, excluded_category_ids: list[int] | None = None,
                                       structure_ids: list[int] | None = None) -> list[TicketCategory]:
        raise ValueError("L'estensione non legge ancora il catalogo")

    async def get_user_tickets(self, open_only: bool = False) -> dict[str, Any]:
        raise ValueError("L'estensione non legge ancora le richieste inviate")

    async def get_user_ticket(self, code: str) -> dict[str, Any]:
        raise ValueError("L'estensione non legge ancora le richieste inviate")
