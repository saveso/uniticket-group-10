import os
from typing import Any
from urllib.parse import quote

import httpx

from pydantic import TypeAdapter

from ..forms.tables import with_first_rows
from .api import SEARCH_RESULTS, FormSchema, FormValidationResult, Structure, TicketCategory, UniTicketAPI


class UniTicketClient(UniTicketAPI):
    # https://pydantic.dev/docs/validation/latest/concepts/type_adapter/
    # it is recommended to create a TypeAdapter for a given type just once and reuse it
    _structure_adapter = TypeAdapter(list[Structure])
    _ticket_adapter = TypeAdapter(list[TicketCategory])
    _validation_adapter = TypeAdapter(FormValidationResult)

    def __init__(self, *, session_cookie: str, base_url: str | None = None):
        if base_url is None:
            base_url = os.environ["UNITICKET_API_URL"]
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Cookie": session_cookie},
            timeout=10.0,
        )

    async def __aenter__(self):
        await self._client.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return await self._client.__aexit__(exc_type, exc_value, traceback)

    async def get_structures(self) -> list[Structure]:
        response = await self._client.get("assistant/structures/")
        response.raise_for_status()
        return self._structure_adapter.validate_python(response.json())

    async def get_ticket_categories(self) -> list[TicketCategory]:
        response = await self._client.get("assistant/categories/")
        response.raise_for_status()
        return self._ticket_adapter.validate_python(response.json())

    async def get_user_tickets(self, open_only: bool = False) -> dict[str, Any]:
        response = await self._client.get("assistant/tickets/", params={"open": "1"} if open_only else None)
        response.raise_for_status()
        return response.json()

    async def get_user_ticket(self, code: str) -> dict[str, Any]:
        # il codice lo scrive il modello: con quote un "../" resta un codice e non cambia indirizzo
        response = await self._client.get(f"assistant/tickets/{quote(code, safe='')}/")
        response.raise_for_status()
        return response.json()

    async def search_ticket_categories(
        self,
        query: str,
        excluded_category_ids: list[int] | None = None,
        structure_ids: list[int] | None = None,
    ) -> list[TicketCategory]:
        response = await self._client.get(
            "assistant/search/",
            params={
                "query": query,
                "top_k": SEARCH_RESULTS,
                "excluded_category_ids": excluded_category_ids or [],
                "structure_ids": structure_ids or [],
            },
        )
        response.raise_for_status()
        return self._ticket_adapter.validate_python(response.json())

    # Legge lo schema usando la sessione già impostata sul client.
    async def get_form_schema(self, ticket_id: int) -> FormSchema:
        if type(ticket_id) is not int or ticket_id <= 0:
            raise ValueError("ticket_id deve essere un intero positivo")
        response = await self._client.get(f"assistant/categories/{ticket_id}/form-schema/")
        response.raise_for_status()
        schema = FormSchema.model_validate(response.json())
        if schema.category_id != ticket_id:
            raise ValueError("Lo schema ricevuto appartiene a una categoria diversa")
        return with_first_rows(schema)

    async def validate_form(
        self,
        category_id: int,
        data: dict[str, Any],
    ) -> FormValidationResult:
        response = await self._client.post(
            f"assistant/categories/{category_id}/form-validation/",
            json={"data": data},
        )
        response.raise_for_status()
        return self._validation_adapter.validate_python(response.json())