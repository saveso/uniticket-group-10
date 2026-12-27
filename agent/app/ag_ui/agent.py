import json
import logging

from ag_ui.core import EventType, RunAgentInput, RunErrorEvent
from ag_ui_langgraph import LangGraphAgent
from langchain_core.messages import HumanMessage

from ..client.context import ConversationContext
from ..privacy import PersonalData, split_open

ALLOWED_EVENTS = {
    EventType.RUN_STARTED,
    EventType.RUN_FINISHED,
    EventType.RUN_ERROR,
    EventType.TEXT_MESSAGE_START,
    EventType.TEXT_MESSAGE_CONTENT,
    EventType.TEXT_MESSAGE_END,
    EventType.TOOL_CALL_START,
    EventType.TOOL_CALL_END,
    EventType.TOOL_CALL_RESULT,
    EventType.STATE_SNAPSHOT,
    EventType.CUSTOM,
}
# le card da mostrare e i valori da scrivere nel modulo
SHOWN_RESULTS = {"suggest_tickets", "set_field", "attach_document", "remember", "set_memory"}
# i tool il cui risultato il widget applica (nella pagina o nella memoria): se non è riuscito sa solo questo
APPLIED_BY_WIDGET = {"set_field", "attach_document", "remember", "set_memory"}
# degli altri tool usati, il widget mostra solo che hanno finito
HIDDEN_RESULT = "true"
# se un campo non è stato scritto, il widget deve sapere solo questo
NOT_APPLIED = '{"ok": false}'

logger = logging.getLogger(__name__)


# Come il limite di Django (assistant/document.py): un documento più lungo non arriva dal widget.
DOCUMENT_MAX_CHARS = 20000


def from_client(state) -> dict:
    """Dello state del client teniamo i valori del modulo e il documento che Django ha appena letto, se è ben fatto.

    Il documento vale quanto un messaggio dell'utente: il guardrail lo giudica prima che lo legga il modello.
    """
    # senza valori il modulo è vuoto: quelli rimasti nella conversazione possono essere di un altro modulo
    kept = {"form_fields": {}, **only_form_fields(state)}
    document = state.get("document") if isinstance(state, dict) else None
    if (isinstance(document, dict) and isinstance(document.get("name"), str) and isinstance(document.get("text"), str)
            and 0 < len(document["text"]) <= DOCUMENT_MAX_CHARS):
        kept["document"] = {"name": " ".join(document["name"].split())[:120], "text": document["text"]}
        if document.get("ocr") is True:
            # letto da una scansione o da una foto: il testo può avere errori di lettura
            kept["document"]["ocr"] = True
        # appena allegato conta come nuovo, anche se è lo stesso già usato per un altro modulo
        kept["document_routed"] = None
    return kept


def only_form_fields(state) -> dict:
    """Dello state teniamo solo form_fields, se è un dizionario: lo facciamo con quello del client e con il nostro."""
    fields = state.get("form_fields") if isinstance(state, dict) else None
    return {"form_fields": dict(fields)} if isinstance(fields, dict) else {}

def applied(result: str) -> bool:
    """Ci dice se set_field ha scritto il valore nel modulo"""
    try:
        return json.loads(result).get("ok") is True
    except (ValueError, AttributeError):
        return False
    
def browser_result(name: str | None, content: str) -> str:
    """Il risultato di un tool come lo vede il widget: le card e i valori da scrivere, degli altri solo che hanno finito."""
    if name not in SHOWN_RESULTS:
        return HIDDEN_RESULT
    if name in APPLIED_BY_WIDGET and not applied(content):
        return NOT_APPLIED
    return content


def for_browser(event, tool_names: dict[str, str]):
    """togliamo dall'evento quello che al widget non serve, perché dal browser si può leggere tutto.

    Lo state contiene anche i messaggi, con le chiamate ai tool e i loro argomenti, e i risultati dei tool
    contengono il testo delle pagine trovate. `tool_names` serve perché il risultato non dice di quale tool è.
    """
    if event.type == EventType.TOOL_CALL_START:
        tool_names[event.tool_call_id] = event.tool_call_name
    elif event.type == EventType.STATE_SNAPSHOT:
        return event.model_copy(update={"snapshot": only_form_fields(event.snapshot)})
    elif event.type == EventType.TOOL_CALL_RESULT:
        content = browser_result(tool_names.get(event.tool_call_id), event.content)
        if content != event.content:
            return event.model_copy(update={"content": content})
    elif event.type == EventType.RUN_FINISHED:
        # qui l'adapter mette il nome del modello e i token usati
        return event.model_copy(update={"usage": None})
    return event


class SaferAgent(LangGraphAgent):
    def __init__(self, *, allow_events: set[EventType] | None = ALLOWED_EVENTS, **kwargs):
        super().__init__(**kwargs)
        self.allow_events = allow_events

    def clone(self):
        agent = super().clone()
        agent.allow_events = self.allow_events
        return agent

    def langgraph_default_merge_state(self, state, messages, input):
        # dal client accettiamo come nuovi solo i messaggi dell'utente: senza questo si potrebbe
        # mandare un messaggio finto di sistema o dell'assistente e saltare il guardrail
        known = {message.id for message in state.get("messages", [])}
        messages = [message for message in messages if message.id in known or isinstance(message, HumanMessage)]
        return super().langgraph_default_merge_state(state, messages, input)

    async def run(self, input: RunAgentInput):
        # questi campi li manda il client e l'adapter li usa senza controlli, quindi li svuotiamo:
        # con nodeName si potrebbe ripartire da un nodo dopo il guardrail; dello state teniamo solo
        # form_fields, che il guardrail giudica come primo nodo del grafo, prima di ogni altro uso
        input = input.model_copy(update={
            "forwarded_props": {},
            "resume": None,
            "state": from_client(input.state),
        })
        tool_names = {}
        async for event in super().run(input):
            if self.allow_events is not None and event.type not in self.allow_events:
                continue
            if event.type == EventType.RUN_ERROR:
                logger.error(event.message)
                yield RunErrorEvent(type=EventType.RUN_ERROR, message="An unexpected error occurred.")
            else:
                yield for_browser(event, tool_names)


class UniTicketAgent(SaferAgent):
    _runtime_context: ConversationContext | None = None

    def for_request(self, context: ConversationContext) -> "UniTicketAgent":
        """Crea una nuova istanza dell'agente con il contesto runtime nuovo."""
        agent = self.clone()
        if agent is self:
            raise RuntimeError("Agent cloning returned the original instance")

        if context is self._runtime_context:
            raise ValueError("Runtime context must be a new instance")

        agent._runtime_context = context
        return agent

    async def run(self, input: RunAgentInput):
        """Il testo arriva a pezzi direttamente dal modello: i segnaposto si sostituiscono qui, prima del browser."""
        user = self._runtime_context.user if self._runtime_context else None
        personal = PersonalData(user, only_form_fields(input.state).get("form_fields"))
        kept, last = "", None
        async for event in super().run(input):
            if event.type == EventType.TEXT_MESSAGE_CONTENT:
                text, kept = split_open(kept + event.delta)
                last = event
                if text:
                    yield event.model_copy(update={"delta": personal.show(text)})
                continue
            if kept:  # il messaggio è finito con una graffa aperta: era testo
                yield last.model_copy(update={"delta": kept})
                kept = ""
            if event.type == EventType.STATE_SNAPSHOT:
                personal = PersonalData(user, only_form_fields(event.snapshot).get("form_fields"))
            yield event

    def get_stream_kwargs(self, **kwargs):
        if self._runtime_context is None:
            raise RuntimeError("Contesto runtime mancante: crea l'agente con for_request().")

        options = super().get_stream_kwargs(**kwargs)
        options["context"] = self._runtime_context
        return options
