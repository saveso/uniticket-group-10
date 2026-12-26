"""Il nodo del guardrail che mettiamo all'inizio del grafo.

Guardiamo l'ultimo messaggio dell'utente: se non passa rispondiamo noi con un testo fisso e l'agente non parte.
Il messaggio fermato resta nella cronologia, ma nei turni dopo non lo facciamo più leggere al modello.
Guardiamo anche quello che l'utente ha scritto nel modulo aperto, perché arriva al modello pure quello: solo quando
è cambiato dall'ultima volta che è passato, così un modulo già giudicato non costa una chiamata a ogni messaggio.

Se l'utente ha dato un documento lo giudichiamo una volta sola, quando arriva: se non passa lo togliamo.

Con INPUT_GUARD si sceglie cosa fare, come con OUTPUT_GUARD per le risposte:
- `block`, il default: quello che non passa riceve una risposta fissa e l'agente non parte;
- `log`: passa tutto, anche i testi troppo lunghi, e il verdetto finisce solo nel log, senza far aspettare l'utente;
- `off`: passa tutto e Jev non viene chiamato.
"""

import hashlib
import logging
from asyncio import to_thread
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain_core.callbacks import adispatch_custom_event
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.runtime import Runtime

from ..privacy import PersonalData, only_placeholders
from .rules import GuardModel, Verdict, judge

logger = logging.getLogger(__name__)

# oltre questa lunghezza non chiamiamo nemmeno Jev
MAX_CHARS = 2000
# per il modulo il limite è più alto, una descrizione può essere lunga
FORM_MAX_CHARS = 10000
# lo mettiamo sulle nostre risposte fisse, per riconoscerle nei turni dopo
MARK = "guardrail"
# in modalità log giudichiamo pochi messaggi alla volta, così quelli degli altri utenti non restano in coda
LOG_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="input-guard")

# le risposte sono uguali per tutti i casi, così non diciamo quale controllo è scattato
REFUSAL = ("Non posso aiutarti con questa richiesta. Posso aiutarti a trovare il servizio giusto o a capire "
           "come presentare una richiesta.\n\nI can't help with this request. I can help you find the right "
           "service or understand how to submit a request.")
UNAVAILABLE = ("L'assistente non è disponibile in questo momento. Riprova tra poco.\n\n"
               "The assistant is not available right now. Please try again shortly.")
TOO_LONG = ("Il messaggio è troppo lungo, prova a scriverlo più breve.\n\n"
            "Your message is too long, please write a shorter one.")
# se il problema è nel modulo lo diciamo, altrimenti l'utente non capisce perché non rispondiamo più
FORM_REFUSAL = ("Non posso aiutarti con quello che c'è scritto nel modulo. Controlla i campi che hai compilato "
                "e riprova.\n\nI can't help with what is written in the form. Check the fields you filled in "
                "and try again.")
FORM_TOO_LONG = ("Il testo scritto nel modulo è troppo lungo perché io possa aiutarti.\n\n"
                 "The text written in the form is too long for me to help.")
# un documento più lungo di così non arriva nemmeno da Django, ma lo controlliamo anche qui
DOCUMENT_MAX_CHARS = 20000
DOCUMENT_REFUSAL = ("Non posso usare il documento che hai allegato. Puoi scrivermi i dati che ti servono.\n\n"
                    "I can't use the document you attached. You can write the information you need.")
DOCUMENT_TOO_LONG = ("Il documento è troppo lungo perché io possa usarlo.\n\n"
                     "The document is too long for me to use.")


def stopped(message: AnyMessage) -> bool:
    """Ci dice se il messaggio è una nostra risposta fissa."""
    return bool(message.additional_kwargs.get(MARK))


def visible(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Togliamo i messaggi fermati e le nostre risposte fisse, così il modello non li vede.

    Senza questo basterebbe scrivere "continua" per far leggere al modello la richiesta appena rifiutata.
    """
    kept = []
    for message in messages:
        if stopped(message):
            while kept and isinstance(kept[-1], HumanMessage):
                kept.pop()
            continue
        kept.append(message)
    return kept


def new_user_text(messages: list[AnyMessage]) -> str:
    """Il testo scritto dall'utente dopo l'ultima risposta: di solito è un messaggio solo.

    Li prendiamo tutti perché il client potrebbe mandarne due insieme, uno da fermare e uno innocuo in fondo.
    """
    texts = []
    for message in reversed(messages):
        if not isinstance(message, HumanMessage):
            break
        texts.append(message.text)
    return "\n".join(reversed(texts))


class HideStopped(AgentMiddleware):
    """Middleware per gli agenti: prima di chiamare il modello nascondiamo i messaggi fermati."""

    def wrap_model_call(self, request, handler):
        return handler(request.override(messages=visible(request.messages)))

    async def awrap_model_call(self, request, handler):
        return await handler(request.override(messages=visible(request.messages)))


def form_text(state, user=None) -> str:
    """I valori che l'utente ha scritto nel modulo, così come li leggerà il modello.

    I dati personali non partono (privacy.py): il modello legge un segnaposto, quindi non c'è niente da giudicare.
    """
    fields = dict(state.get("form_fields") or {})
    read = {key: value for key, value in PersonalData(user, fields).hide_values(fields).items()
            if not only_placeholders(value)}
    return str(read) if read else ""


async def reply_for(model: GuardModel, text: str, max_chars: int, too_long: str, refusal: str) -> str | None:
    """La risposta fissa da dare per questo testo, oppure None se può passare."""
    if not text:  # non c'è nulla da giudicare
        return None
    if len(text) > max_chars:
        return too_long
    verdict = await to_thread(judge, model, text)
    return {Verdict.BLOCKED: refusal, Verdict.NOT_EVALUATED: UNAVAILABLE}.get(verdict)


def digest(text: str) -> str:
    """L'impronta di un testo: se cambia, è un testo nuovo da giudicare."""
    return hashlib.sha256(text.encode()).hexdigest()


def fingerprint(document: dict) -> str:
    """L'impronta di un documento: se cambia, è un documento nuovo da giudicare."""
    return digest(f"{document.get('name')}\n{document.get('text')}")


def new_form_text(state, user=None) -> str:
    """Il testo del modulo, se il guardrail non l'ha ancora fatto passare così com'è; vuoto altrimenti."""
    text = form_text(state, user)
    return text if text and digest(text) != state.get("form_checked") else ""


def new_document(state) -> dict | None:
    """Il documento dello state, se il guardrail non l'ha ancora giudicato."""
    document = state.get("document")
    return document if document and fingerprint(document) != state.get("document_checked") else None


def log_only(model: GuardModel, text: str, max_chars: int) -> None:
    """In modalità log: il verdetto che avremmo dato, solo nel log. Del testo scriviamo solo la lunghezza."""
    if len(text) > max_chars:
        logger.info("Guardrail (solo log): troppo lungo, %d caratteri", len(text))
    else:
        judge(model, text, label="Guardrail (solo log)")


def make_guardrail_node(model: GuardModel, block: bool = True, judging: bool = True):
    """Crea il nodo con il modello che gli passiamo: Jev, oppure uno finto nei test.

    Con block falso non ferma niente; con anche judging falso (INPUT_GUARD=off) non chiama nemmeno il modello.
    """

    async def guardrail_node(state, runtime: Runtime) -> dict:
        user = getattr(runtime.context, "user", None)
        personal = PersonalData(user)
        document = new_document(state)
        form = new_form_text(state, user)
        # come per il modello: quello che si giudica non deve dire chi è l'utente
        said, read = personal.hide(new_user_text(state["messages"])), personal.hide_names(document["text"]) if document else ""
        # quello che segniamo come giudicato, se passa: il modulo così com'è e il documento
        checked = {**({"form_checked": digest(form)} if form else {}),
                   **({"document_checked": fingerprint(document)} if document else {})}
        if not block and not judging:
            return checked
        if not block:
            for text, max_chars in ((said, MAX_CHARS), (form, FORM_MAX_CHARS), (read, DOCUMENT_MAX_CHARS)):
                if text:
                    LOG_POOL.submit(log_only, model, text, max_chars)
            return checked
        reply = await reply_for(model, said, MAX_CHARS, TOO_LONG, REFUSAL)
        if reply is None:
            # il messaggio va bene, ma controlliamo anche il modulo: Jev lo chiamiamo una seconda volta
            reply = await reply_for(model, form, FORM_MAX_CHARS, FORM_TOO_LONG, FORM_REFUSAL)
        if reply is None and document:
            reply = await reply_for(model, read, DOCUMENT_MAX_CHARS, DOCUMENT_TOO_LONG, DOCUMENT_REFUSAL)
        if reply is None:
            return checked
        message = AIMessage(content=reply, id=str(uuid4()), additional_kwargs={MARK: True})
        # senza questo evento il widget non riceve la risposta, perché non è il modello a scriverla
        await adispatch_custom_event("manually_emit_message", {"message_id": message.id, "message": reply})
        # un documento non giudicato o fermato non resta: l'utente lo riallega se serve
        return {"messages": [message], **({"document": None} if document else {})}

    return guardrail_node


def after_guardrail(state) -> str:
    """Se l'ultimo messaggio è una nostra risposta fissa il turno finisce qui, altrimenti andiamo avanti."""
    messages = state["messages"]
    return "stopped" if messages and stopped(messages[-1]) else "allowed"
