"""Il guardrail su quello che scrive l'LLM.

Il nodo all'inizio del grafo guarda solo quello che scrive l'utente. Qui guardiamo la risposta del modello, perché
una richiesta dannosa può arrivare a pezzi in più messaggi, o da una pagina trovata sul web.
La controlliamo subito dopo la chiamata al modello: in un nodo dopo sarebbe già salvata nella cronologia.

Con OUTPUT_GUARD si sceglie cosa fare:
- `block`, il default: la risposta esce tutta insieme, solo se passa;
- `log`: scriviamo il verdetto nel log e la risposta esce come sempre, senza aspettare Jev;
- `off`: la risposta esce come sempre e Jev non viene chiamato.

Jev può essere un servizio esterno: dei dati personali legge solo che cosa sono, come [iban] (privacy.py).
"""

import logging
import re
from asyncio import to_thread
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain_core.callbacks import adispatch_custom_event
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from ..client.context import UserContext
from ..privacy import PLACEHOLDER, PersonalData, written_by_agent
from .node import UNAVAILABLE, new_user_text
from .rules import GuardModel, Verdict, guard_mode, judge  # noqa: F401 (guard_mode si importa anche da qui)

logger = logging.getLogger(__name__)

# non diamo la colpa alla richiesta dell'utente, perché qui il problema è la nostra risposta
ANSWER_REFUSAL = ("Non riesco a darti una risposta adatta. Prova a riformulare la richiesta, oppure dimmi quale "
                  "servizio ti serve.\n\nI can't give you a suitable answer. Try rephrasing your request, or tell "
                  "me which service you need.")

BLOCK_ANSWER_FROM = 0.5
# con questi metadati l'adapter AG-UI non manda al browser quello che il modello sta ancora scrivendo
HOLD = {"emit-messages": False, "emit-tool-calls": False}
# in modalità log giudichiamo poche risposte alla volta, così i messaggi degli altri utenti non restano in coda
LOG_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="output-guard")

def button(suggestion) -> str:
    """Una risposta rapida scritta come un pulsante. Con il dizionario così com'è, Jev bloccava anche quelle innocue."""
    if not isinstance(suggestion, dict):
        return str(suggestion)
    return f'Pulsante "{suggestion.get("title", "")}": {suggestion.get("prompt", "")}'

def words(text: str) -> set[str]:
    return set(re.split(r"[\s,;]+", text.lower())) - {""}

def own_data(user: UserContext) -> set[str]:
    """Le parole dei dati che sappiamo già dell'utente: nome, email, matricola e quelli del codice fiscale."""
    data = user.model_dump(mode="json", exclude={"is_employee"})
    data |= data.pop("taxpayer_data") or {}
    data |= ((data.pop("memory") or {}).get("values") or {})
    # la data di nascita nei moduli si scrive anche così: 31/12/2004
    data["birthday"] = "/".join(reversed((data.get("date") or "").split("-")))
    return words(" ".join(str(value) for value in data.values() if value))

def shown(answer: AIMessage, own: set[str] = frozenset()) -> str:
    """Quello che l'utente vedrà: il testo, i valori scritti nel modulo e le risposte rapide.
    
    Le altre chiamate ai tool, come le ricerche, non le giudichiamo: l'utente non le vede.
    Non giudichiamo nemmeno i campi che contengono solo i dati dell'utente (`own`): Jev vede un'email senza sapere
    di chi è, la prende per il dato di un altro e bloccherebbe la compilazione.
    """
    parts = [answer.text]
    for call in answer.tool_calls:
        if call["name"] == "set_field":
            value = str(call["args"].get("value", ""))
            # un segnaposto è un dato personale nascosto: non c'è niente da giudicare
            if not words(PLACEHOLDER.sub(" ", value)) <= own:
                parts.append(value)
        elif call["name"] == "suggest_follow_up_suggestions":
            suggestions = call["args"].get("suggestions", "")
            # se il modello sbaglia gli argomenti e non è una lista, giudichiamo quello che ha scritto
            parts += [button(item) for item in suggestions] if isinstance(suggestions, list) else [str(suggestions)]
    return "\n".join(part for part in parts if part.strip())

def readable(text: str) -> str:
    """I segnaposto come parole: {{campo:telefono}} diventa [telefono]. Con le graffe Jev credeva che la risposta svelasse
    come funziona l'assistente, e fermava anche un riepilogo dei campi compilati."""
    return PLACEHOLDER.sub(lambda match: f"[{match[1].removeprefix('campo:').replace('_', ' ').lower()}]", text)

def indented(text: str) -> str:
    """Rientriamo le righe dopo la prima, così nessuno può scriverne una con "Assistente:" che sembri la nostra."""
    return text.replace("\n", "\n  ")

def exchange(messages: list[AnyMessage], answer: AIMessage, own: set[str] = frozenset()) -> str:
    """Quello che diamo da leggere a Jev: la richiesta e tutto quello che abbiamo risposto in questo turno.
    
    Se la risposta è solo "sì, puoi farlo", senza la richiesta non si capisce. Se il modello scrive una parte
    prima di chiamare un tool e una dopo, l'utente le legge insieme e quindi le giudichiamo insieme.
    """
    start = max((i + 1 for i, message in enumerate(messages) if isinstance(message, HumanMessage)), default=0)
    said = [shown(message, own) for message in [*messages[start:], answer] if isinstance(message, AIMessage)]
    request, text = new_user_text(messages[:start]), "\n".join(part for part in said if part)
    return f"{indented(request)}\nAssistente: {indented(text)}"

class OutputGuard:
    """Giudica le risposte del modello e, se deve bloccare, le manda al browser solo dopo il giudizio."""
    
    def __init__(self, model: GuardModel, block: bool = True, judging: bool = True):
        self.model = model
        self.block = block
        # con OUTPUT_GUARD=off non si giudica: nessuna chiamata a Jev
        self.judging = block or judging

    @classmethod
    def from_mode(cls, model: GuardModel, mode: str) -> "OutputGuard":
        """Il guardrail come lo chiede OUTPUT_GUARD: block, log oppure off."""
        mode = guard_mode(mode)
        return cls(model, block=mode == "block", judging=mode != "off")
        
    def hold(self, llm: BaseChatModel) -> BaseChatModel:
        """Il modello da dare agli agenti: se dobbiamo bloccare, quello che scrive non deve uscire da solo."""
        return llm.model_copy(update={"metadata": {**(llm.metadata or {}), **HOLD}}) if self.block else llm
    
    async def check(self, messages: list[AnyMessage], answer: AIMessage, user: UserContext,
                    fields: dict[str, Any] | None = None) -> AIMessage:
        """La risposta da tenere: quella del modello, oppure una fissa senza chiamate ai tool se non passa.

        `fields` sono i valori del modulo aperto: anche quelli scritti a mano nella pagina si nascondono a Jev.
        """
        if not self.judging:
            return answer
        own = own_data(user)
        *before, hidden = PersonalData(user, fields, written_by_agent(messages)).hide_messages([*messages, answer])
        text = readable(exchange(before, hidden, own)) if shown(hidden, own) else ""
        if not self.block:
            if text:
                LOG_POOL.submit(judge, self.model, text, BLOCK_ANSWER_FROM, "Guardrail output (solo log)")
            return answer
        verdict = Verdict.ALLOWED
        if text:
            verdict = await to_thread(judge, self.model, text, BLOCK_ANSWER_FROM, "Guardrail output")
        fixed = {Verdict.BLOCKED: ANSWER_REFUSAL, Verdict.NOT_EVALUATED: UNAVAILABLE}.get(verdict)
        if fixed:
            answer = AIMessage(content=fixed, id=str(uuid4()))
        else:
            # l'adapter riconosce dall'id le chiamate che abbiamo trattenuto e non le manda più. 
            # Con un id nuovo le manda quando il tool finisce, e il widget scrive il valore nel modulo
            calls = [{**call, "id": f"call_{uuid4().hex}"} for call in answer.tool_calls]
            answer = answer.model_copy(update={"id": answer.id or str(uuid4()), "tool_calls": calls})
        if answer.text:
            await adispatch_custom_event("manually_emit_message", {"message_id": answer.id, "message": answer.text})
        return answer
    
class CheckAnswer(AgentMiddleware):
    """Middleware per gli agenti fatti con create_agent: giudica ogni risposta prima che entri nello state."""
    
    def __init__(self, guard: OutputGuard):
        super().__init__()
        self.guard = guard
        
    async def awrap_model_call(self, request, handler):
        response = await handler(request)
        user = request.runtime.context.user
        response.result[-1] = await self.guard.check(request.messages, response.result[-1], user,
                                                     request.state.get("form_fields"))
        return response