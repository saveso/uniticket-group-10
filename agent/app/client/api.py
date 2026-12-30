from typing import Any, Protocol, runtime_checkable
from pydantic import BaseModel, Field, JsonValue

# Quanti moduli si chiedono alla ricerca: il massimo che uniTicket accetta. Jev ne legge solo 14, ma prima di dire che un
# dipartimento non ha un modulo si guardano i suoi anche tra gli altri (decision/department.py). Con 50 la "Richiesta
# missione" del DIMES restava fuori, e a chi chiedeva l'autorizzazione per una trasferta si diceva che non c'è.
SEARCH_RESULTS = 100


class Structure(BaseModel):
    id: int
    name: str
    description: str | None


class TicketCategory(BaseModel):
    id: int
    name: str
    description: str | None
    structure_id: int = Field(gt=0, strict=True)
    structure_name: str
    url: str


# Descrive i dati ricevuti, senza applicare nuove validazioni ai valori del modulo.
class FormField(BaseModel):
    id: str
    label: str
    type: str
    required: bool
    constraints: dict[str, JsonValue]
    initial_value: JsonValue
    disabled: bool = False
    fields: list["FormField"] | None = None
    # la tabella di cui il campo è una cella (forms/tables.py)
    table: str | None = None


class FormSchema(BaseModel):
    category_id: int = Field(gt=0, strict=True)
    module_id: int = Field(gt=0, strict=True)
    # il nome della tipologia e la struttura che la offre
    name: str = ""
    structure_name: str = ""
    fields: list[FormField]


class FieldValidationError(BaseModel):
    field: str | None
    code: str
    message: str


class FormValidationResult(BaseModel):
    valid: bool
    missing_fields: list[str]
    errors: list[FieldValidationError]


@runtime_checkable
class UniTicketAPI(Protocol):
    async def get_form_schema(self, ticket_id: int) -> FormSchema:
        """Return the active form schema for a TicketCategory accessible to the current user."""

    async def get_structures(self) -> list[Structure]:
        """Return structures with categories available to the current user."""

    async def get_ticket_categories(self) -> list[TicketCategory]:
        """Return ticket categories available to the current user."""

    async def get_user_tickets(self, open_only: bool = False) -> dict[str, Any]:
        """Return the tickets the current user has sent, newest first."""

    async def get_user_ticket(self, code: str) -> dict[str, Any]:
        """Return one ticket of the current user, with its last messages."""

    async def search_ticket_categories(
        self,
        query: str,
        excluded_category_ids: list[int] | None = None,
        structure_ids: list[int] | None = None,
    ) -> list[TicketCategory]:
        """Search available categories, excluding IDs and optionally limiting structures."""

    async def validate_form(
        self,
        category_id: int,
        data: dict[str, Any],
    ) -> FormValidationResult:
        """Validate ticket form data without creating or modifying a ticket."""