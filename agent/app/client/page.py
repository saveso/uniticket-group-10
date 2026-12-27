"""uniTicket come lo vede l'estensione del browser: i dati letti dalla pagina, senza sessione e senza chiamate a uniTicket.

Il cookie dell'utente resta nel browser: l'estensione manda, insieme a ogni messaggio, il modulo aperto e il catalogo dei
moduli che l'utente può aprire.
"""

import re
from typing import Any

from ..forms.tables import form_with_rows, with_first_rows
from ..forms.values import field_value, is_empty
from .api import (FieldValidationError, FormField, FormSchema, FormValidationResult, Structure, TicketCategory,
                  UniTicketAPI)
from .page_questions import UNAVAILABLE, PageQuestions
from .page_search import PageSearch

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

    def __init__(self, form: FormSchema | None = None, catalog: list[TicketCategory] | None = None,
                 search: PageSearch | None = None, questions: PageQuestions | None = None):
        self._form = with_first_rows(form) if form else None
        self._catalog, self._search = catalog, search or PageSearch()
        self._questions = questions

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None

    async def get_form_schema(self, ticket_id: int) -> FormSchema:
        if self._form is None or self._form.category_id != ticket_id:
            raise ValueError("L'estensione non ha mandato questo modulo")
        return self._form

    async def validate_form(self, category_id: int, data: dict[str, Any]) -> FormValidationResult:
        schema = form_with_rows(await self.get_form_schema(category_id), data)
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

    async def get_ticket_categories(self) -> list[TicketCategory]:
        if self._catalog is None:
            raise ValueError("L'estensione non è riuscita a leggere il catalogo")
        return self._catalog

    async def get_structures(self) -> list[Structure]:
        names = {category.structure_id: category.structure_name for category in await self.get_ticket_categories()}
        return [Structure(id=structure_id, name=name, description=None) for structure_id, name in names.items()]

    async def search_ticket_categories(self, query: str, excluded_category_ids: list[int] | None = None,
                                       structure_ids: list[int] | None = None) -> list[TicketCategory]:
        return await self._search.rank(query, [
            category for category in await self.get_ticket_categories()
            if category.id not in (excluded_category_ids or ())
            and (not structure_ids or category.structure_id in structure_ids)
        ])

    # le richieste già inviate stanno nelle pagine dell'utente: le legge l'estensione, quando l'agente le chiede
    async def get_user_tickets(self, open_only: bool = False) -> dict[str, Any]:
        return await self._questions.ask(open_only=open_only) if self._questions else UNAVAILABLE

    async def get_user_ticket(self, code: str) -> dict[str, Any]:
        return await self._questions.ask(code=code) if self._questions else UNAVAILABLE
