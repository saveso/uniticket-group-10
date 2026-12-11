import asyncio
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.tools import shared as tools

REPLIES = [{"title": "Studente", "prompt": "Sono uno studente."}]
SUGGESTION_FIELDS = tools.FollowUpSuggestion.model_json_schema()["properties"]
MAX_TITLE_LENGTH = SUGGESTION_FIELDS["title"]["maxLength"]
MAX_PROMPT_LENGTH = SUGGESTION_FIELDS["prompt"]["maxLength"]
MAX_SUGGESTIONS = tools.FollowUpSuggestions.model_json_schema()["properties"]["suggestions"]["maxItems"]


@pytest.mark.parametrize("suggestions", [
    REPLIES * (MAX_SUGGESTIONS + 1),
    [{"title": "x" * (MAX_TITLE_LENGTH + 1), "prompt": "ok"}],
    [{"title": "ok", "prompt": "x" * (MAX_PROMPT_LENGTH + 1)}],
    [{"title": "  ", "prompt": "ok"}],
    [{"title": "ok", "prompt": "  "}],
    [{"prompt": "ok"}],
    [{"title": "ok"}],
    ["Sono uno studente."],
])
def test_follow_up_suggestion_tool_rejects_invalid_arguments_before_emitting(monkeypatch, suggestions):
    emit = AsyncMock()
    monkeypatch.setattr(tools, "adispatch_custom_event", emit)
    with pytest.raises(ValidationError):
        asyncio.run(tools.suggest_follow_up_suggestions.ainvoke({"suggestions": suggestions}))
    emit.assert_not_awaited()


@pytest.mark.parametrize("suggestions", [
    [{"title": "x" * MAX_TITLE_LENGTH, "prompt": "x" * MAX_PROMPT_LENGTH}],
    REPLIES * MAX_SUGGESTIONS,
])
def test_follow_up_suggestion_tool_accepts_the_configured_limits(monkeypatch, suggestions):
    emit = AsyncMock()
    monkeypatch.setattr(tools, "adispatch_custom_event", emit)
    result = asyncio.run(tools.suggest_follow_up_suggestions.ainvoke({"suggestions": suggestions}))
    emit.assert_awaited_once_with("follow_up_suggestions", {"suggestions": suggestions})
    assert result is True


def test_a_failed_emit_reaches_the_model_instead_of_ending_the_answer(monkeypatch):
    monkeypatch.setattr(tools, "adispatch_custom_event", AsyncMock(side_effect=RuntimeError("no run")))

    result = asyncio.run(tools.suggest_follow_up_suggestions.ainvoke({"suggestions": REPLIES}))

    assert "Continue without reply buttons" in result
