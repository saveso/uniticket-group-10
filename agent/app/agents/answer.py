"""Una risposta che l'utente possa leggere: se il modello chiude il turno senza scrivere niente, gliela chiediamo."""

import logging
from collections.abc import Awaitable, Callable
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain_core.callbacks.manager import adispatch_custom_event
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage

logger = logging.getLogger(__name__)

# I tool dopo i quali il turno finisce: chiamati da soli, senza testo, lasciano l'utente con un messaggio vuoto.
ENDS_TURN = {"suggest_follow_up_suggestions"}
ASK_FOR_TEXT = ("Your answer shows nothing to the user. Write now your reply to the user, in their language: in a "
                "few words, what you did and what is still missing, if anything. Do not call tools.")
# Il testo scritto insieme ai tool arriva subito all'utente: dopo i tool il modello lo riscriveva quasi uguale.
ALREADY_SAID = ("In this turn you already wrote a text to the user, above, and they have read it. Do not repeat it: go "
                "on from it with only what is new, such as what is still missing or a tool that failed, or write "
                "nothing if there is nothing to add.")
FALLBACK = ("Non sono riuscito a scriverti una risposta. Controlla la pagina e, se serve, riscrivimi il messaggio.\n\n"
            "I couldn't write you an answer. Check the page and, if needed, write me your message again.")


def said_something(messages: list[AnyMessage]) -> bool:
    """Se in questo turno, dopo l'ultimo messaggio dell'utente, il modello ha già scritto qualcosa."""
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return False
        if isinstance(message, AIMessage) and message.text.strip():
            return True
    return False


def silent(answer: AIMessage) -> bool:
    """Se con questa risposta il turno finisce senza niente da leggere."""
    return not answer.text.strip() and all(call["name"] in ENDS_TURN for call in answer.tool_calls)


async def with_text(messages: list[AnyMessage], answer: AIMessage,
                    ask: Callable[[list[AnyMessage]], Awaitable[AIMessage]], emit: bool) -> AIMessage:
    """La risposta da tenere: se il turno finirebbe senza niente da leggere, chiediamo una volta il testo al modello.

    `ask` chiama il modello senza tool. Se anche così non scrive, rispondiamo con un testo fisso: `emit` dice se
    mandarlo noi al browser, perché quando il guardrail d'uscita blocca lo manda già lui. Le chiamate ai tool della
    risposta, come i pulsanti di risposta, restano.
    """
    logger.info("Risposta del modello: %d caratteri di testo, tool %s",
                len(answer.text.strip()), [call["name"] for call in answer.tool_calls])
    if not silent(answer) or said_something(messages):
        return answer
    logger.warning("Il modello ha chiuso il turno senza testo: gli chiediamo di rispondere")
    retry = await ask([*messages, SystemMessage(content=ASK_FOR_TEXT)])
    if retry.text.strip():
        return retry.model_copy(update={"tool_calls": answer.tool_calls, "id": retry.id or str(uuid4())})
    logger.warning("Ancora senza testo: rispondiamo con il testo fisso")
    fixed = answer.model_copy(update={"content": FALLBACK, "id": answer.id or str(uuid4())})
    if emit:
        await adispatch_custom_event("manually_emit_message", {"message_id": fixed.id, "message": fixed.text})
    return fixed


class AnswerWithText(AgentMiddleware):
    """Middleware per gli agenti fatti con create_agent: nessun turno finisce senza una risposta da leggere.

    Va dopo CheckAnswer nella lista, così la risposta chiesta di nuovo passa anche dal guardrail d'uscita.
    """

    def __init__(self, emit: bool):
        super().__init__()
        self.emit = emit

    async def awrap_model_call(self, request, handler):
        response = await handler(request)

        async def ask(messages: list[AnyMessage]) -> AIMessage:
            return (await handler(request.override(messages=messages, tools=[]))).result[-1]

        response.result[-1] = await with_text(request.messages, response.result[-1], ask, self.emit)
        return response
