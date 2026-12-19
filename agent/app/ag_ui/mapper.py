"""Map the Django-enriched AG-UI request payload to conversation context data."""

from typing import Any

from pydantic import ValidationError

from ..client.context import MemoryContext, TaxpayerData, UserContext


def _to_identifier(raw: Any) -> int | None:
    """La matricola, oppure None se Django non l'ha mandata: 0 sembrerebbe una matricola vera."""
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        return None
    return raw


def _to_memory(raw: Any) -> MemoryContext | None:
    """La memoria come la manda Django; None se manca o è malformata, come se fosse spenta."""
    if not isinstance(raw, dict):
        return None
    try:
        return MemoryContext.model_validate(raw)
    except ValidationError:
        return None


def _to_category_id(raw: Any) -> int | None:
    if raw in (None, "") or isinstance(raw, bool):
        return None
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None



def map_conversation_context(request_data: dict[str, Any]) -> dict[str, Any]:
    user_ctx_data = request_data.get("user") or {}

    raw_taxpayer_data = user_ctx_data.get("taxpayer_data")
    taxpayer_data = TaxpayerData.model_validate(raw_taxpayer_data) if raw_taxpayer_data is not None else None

    category_id = _to_category_id(request_data.get("category_id"))

    return {
        "user": UserContext(
            first_name=user_ctx_data.get("first_name") or "",
            last_name=user_ctx_data.get("last_name") or "",
            email=user_ctx_data.get("email") or "",
            taxpayer_data=taxpayer_data,
            identifier=_to_identifier(user_ctx_data.get("identifier")),
            is_employee=bool(user_ctx_data.get("is_employee", False)),
            memory=_to_memory(user_ctx_data.get("memory")),
        ),
        "category_id": category_id,
    }
