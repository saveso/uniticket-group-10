"""Tool disponibili a entrambi gli agenti."""

import os
from typing import Any
from urllib.parse import urlsplit

from langchain_core.callbacks import adispatch_custom_event
from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import ToolException, tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field
from tavily import AsyncTavilyClient

from .tickets import TICKET_TOOLS


def _is_unical_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    host = parsed.hostname
    if parsed.scheme != "https" or host is None:
        return False
    host = host.rstrip(".")
    return host == "unical.it" or host.endswith(".unical.it")


# Con "rispondi senza" il modello diceva di non aver trovato niente, o spiegava a memoria sbagliando.
SAY_NO_SEARCH = ("Di' all'utente che adesso non puoi cercare sui siti UniCal: non dire che hai cercato o che "
                 "l'informazione non c'è, e non rispondere a memoria.")


@tool(parse_docstring=True)
async def search_unical_web(query: str) -> list[dict[str, str]]:
    """Search official UniCal websites for university procedures, services, and acronyms.

    Args:
        query: The information to find on official UniCal websites.
    """
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        raise ToolException(f"La ricerca sui siti UniCal non è configurata (manca TAVILY_API_KEY). {SAY_NO_SEARCH}")

    try:
        async with AsyncTavilyClient(api_key=api_key) as client:
            payload = await client.search(
                query=query,
                include_domains=["unical.it"],
                include_domains_mode="restrict",
                max_results=5,
                search_depth="basic",
            )
    except Exception as error:
        raise ToolException(f"La ricerca sui siti UniCal non ha risposto. {SAY_NO_SEARCH}") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ToolException(f"La ricerca sui siti UniCal ha dato una risposta non valida. {SAY_NO_SEARCH}")
    return [
        {"title": result.get("title", ""), "url": result["url"], "content": result.get("content", "")}
        for result in payload["results"]
        if isinstance(result, dict) and _is_unical_url(result.get("url"))
    ]


class FollowUpSuggestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=32)
    prompt: str = Field(min_length=1, max_length=300)


class FollowUpSuggestions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggestions: list[FollowUpSuggestion] = Field(max_length=5)


@tool(args_schema=FollowUpSuggestions, return_direct=True)
async def suggest_follow_up_suggestions(suggestions: list[FollowUpSuggestion]):
    """Show follow-up suggestions to the user as optional reply buttons.

    Use this tool when you want to offer possible answers to a question you are about to ask
    the user.

    Replies must be in the user's language. Keep them distinct, concise, and relevant to the
    question and conversation context. Do not invent information or assume facts about the user.
    Never offer invented examples or placeholders for personal data as reply buttons.
    When asking for street addresses, house numbers, postal codes, names, phone numbers,
    emails, dates of birth, or identifiers, request free text instead. Only offer such
    values as choices if the user has already supplied those exact alternatives.
    Each suggestion contains a title shown on the button anda prompt sent as the user's message when clicked.

    Do not call this tool when there are no meaningful options or the user must supply free text.
    This only displays optional reply buttons; it does not answer the user or submit a ticket.
    """
    try:
        await adispatch_custom_event("follow_up_suggestions", {
            "suggestions": [suggestion.model_dump() for suggestion in suggestions],
        })
    except Exception as exc:
        raise ToolException(
            "Unable to emit follow-up suggestions. "
            "Continue without reply buttons.") from exc

    return True


# Senza questo limite i due agenti potevano ripassarsi lo stesso messaggio fino al recursion_limit, e l'utente vedeva un errore.
ANSWER_YOURSELF = ("Non passato: questo messaggio te l'ha appena dato l'altro agente. Rispondi tu all'utente, con quello che "
                   "puoi fare, o chiedigli che cosa vuole.")


def this_turn(messages: list[AnyMessage]) -> list[AnyMessage]:
    """I messaggi dopo l'ultimo dell'utente."""
    return messages[max((i + 1 for i, message in enumerate(messages) if isinstance(message, HumanMessage)), default=0):]


def without_refused_handoff(tools: list, messages: list[AnyMessage]) -> list:
    """I tool da dare al modello: dopo un passaggio rifiutato quello per passare non c'è più, e gli resta da rispondere."""
    if not any(isinstance(message, ToolMessage) and message.content == ANSWER_YOURSELF for message in this_turn(messages)):
        return tools
    return [tool for tool in tools if not getattr(tool, "name", "").endswith("_handoff")]


def hand_off(runtime: ToolRuntime, agent: str, done: str) -> Command | str:
    """Passa il turno all'altro agente, con tutto quello che questo ha scritto e fatto dopo l'ultimo messaggio dell'utente.

    Il nodo dell'agente si ferma qui e non restituisce i suoi messaggi: senza, dalla conversazione sparirebbero i testi
    e le card già mostrati. Quelli che il grafo ha già hanno lo stesso id e non si ripetono. Dell'ultimo messaggio
    resta solo la chiamata del passaggio: le altre fatte insieme non avranno un risultato, e una chiamata senza
    risultato il provider la rifiuta a ogni messaggio dopo.

    Un messaggio dell'utente si passa una volta sola: l'agente che lo riceve non può ripassarlo.
    """
    *before, last = this_turn(runtime.state["messages"])
    if any(call["name"].endswith("_handoff") for message in before for call in getattr(message, "tool_calls", ())):
        return ANSWER_YOURSELF
    last = last.model_copy(update={"tool_calls": [call for call in last.tool_calls
                                                  if call["id"] == runtime.tool_call_id]})
    return Command(goto="state_sync", graph=Command.PARENT, update={
        "current_agent": agent,
        "messages": [*before, last, ToolMessage(content=done, tool_call_id=runtime.tool_call_id)],
    })


# Con LangGraph 1.x il ToolNode rilancia ogni errore di un tool tranne gli argomenti sbagliati, e la risposta
# finisce con un errore. Con handle_tool_error un ToolException diventa il risultato del tool: lo legge il modello.
search_unical_web.handle_tool_error = True
suggest_follow_up_suggestions.handle_tool_error = True

SHARED_TOOLS = (suggest_follow_up_suggestions, search_unical_web, *TICKET_TOOLS)
