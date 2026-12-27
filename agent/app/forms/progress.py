"""A che punto è il modulo aperto: cosa manca e chi lo deve dare. Lo calcola il codice, non il modello."""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .values import is_empty

# Campi che l'assistente non può scrivere: un allegato lo carica l'utente, e una tabella facoltativa nella pagina non ha
# righe finché l'utente non ne aggiunge una. Di quelle obbligatorie si compila la prima riga (forms/tables.py).
ON_THE_PAGE = ("file", "array")
# Con più opzioni di così non si elencano: l'utente risponde a parole sue e il modello trova l'opzione.
MAX_LISTED_OPTIONS = 8


@dataclass(frozen=True)
class Progress:
    """I campi obbligatori ancora vuoti, divisi per chi li deve riempire e come."""

    to_ask: list[dict] = field(default_factory=list)  # dati da chiedere all'utente
    to_confirm: list[dict] = field(default_factory=list)  # dichiarazioni da accettare
    on_the_page: list[dict] = field(default_factory=list)  # allegati e tabelle

    @property
    def complete(self) -> bool:
        """L'assistente ha finito: resta al massimo quello che l'utente aggiunge nella pagina."""
        return not self.to_ask and not self.to_confirm


def form_progress(schema: dict[str, Any], values: dict[str, Any]) -> Progress:
    """Cosa manca in un modulo, dato il suo schema e i valori scritti finora."""
    progress = Progress()
    for item in schema.get("fields") or []:
        if not item.get("required") or item.get("disabled") or item["type"] == "hidden":
            continue
        if not is_empty(values.get(item["id"])):
            continue
        if item["type"] in ON_THE_PAGE:
            progress.on_the_page.append(item)
        elif item["type"] == "boolean":  # una casella obbligatoria va per forza spuntata: è una dichiarazione
            progress.to_confirm.append(item)
        else:
            progress.to_ask.append(item)
    return progress


def option_labels(item: dict) -> list[str]:
    """Le opzioni di una scelta come le legge l'utente, senza quella vuota."""
    choices = (item.get("constraints") or {}).get("choices") or []
    return [" ".join(str(choice.get("label") or choice["value"]).split()) for choice in choices if choice.get("value")]


def describe(item: dict) -> str:
    """Una riga per il modello: identificativo, etichetta, tipo e, se sono poche, le opzioni."""
    line = f"- {item['id']} | {' '.join(str(item.get('label', '')).split())} | {item['type']}"
    options = option_labels(item)
    if not options:
        return line
    if len(options) > MAX_LISTED_OPTIONS:
        return f"{line} | {len(options)} options, see the schema"
    return f"{line} | options: {' / '.join(options)}"


def status_text(progress: Progress, values: dict[str, Any], problems: list[str] | None = None,
                document: str | None = None) -> str:
    """Lo stato del modulo come lo legge il modello prima di ogni risposta.

    `problems` sono gli errori trovati da uniTicket: None se non è stato controllato, vuoto se va tutto bene.
    `document` è il nome del documento che l'utente ha dato in chat, se c'è.
    """
    def section(title: str, items: list[dict]) -> str:
        return f"{title}:\n" + ("\n".join(describe(item) for item in items) or "- nothing")

    parts = [
        "#Form status#\nComputed by the system after your last action. It is always right about what is missing.",
        f"Values in the form:\n{values}",
        section("Required data still missing, to ask the user", progress.to_ask),
        section("Declarations the user still has to confirm", progress.to_confirm),
        section("Attachments and tables, to be added by the user on the page", progress.on_the_page),
    ]
    attachments = [item for item in progress.on_the_page if item["type"] == "file"]
    if document and attachments:
        parts.append(f"The user gave the document «{document}» in this chat: you can put it in one of the attachment "
                     "fields above with attach_document. If it is clearly the file that one of them asks for, attach it "
                     "now, without asking, and say so in your answer, naming the field: the user can remove it from "
                     "the page. If you are not sure that it is the right file, ask the user, naming the field, and "
                     "attach it only after a yes. If the user asks you to attach it, do it, even if it does not look like "
                     "the file the field asks for: you may point that out once, but the choice is the user's. If the user "
                     "said not to attach it, or that they will add the file themselves, do not attach it.")
    if problems:
        parts.append("uniTicket found these problems, fix them or ask the user:\n" + "\n".join(f"- {p}" for p in problems))
    elif progress.complete:
        parts.append("Nothing left to ask. uniTicket has checked the form: no problems." if problems is not None else
                     "Nothing left to ask. uniTicket could not check the form now: say so.")
        # senza, il modello a volte rispondeva "è pronto" a chi chiedeva un altro servizio
        parts.append("If the user's last message asks for another service or form, do not answer about this one: call "
                     "triage_handoff.")
    # le etichette italiane del modulo lo portavano a rispondere in italiano anche a chi scrive in inglese
    parts.append("Write your answer in the language of the user's last message, even if the form is in another one.")
    return "\n\n".join(parts)


def words(text: str) -> set[str]:
    """Le parole di un testo, minuscole e senza accenti: "ROSSÌ" e "rossi" sono la stessa.

    Ogni altro carattere separa: "D'Agostino" ha le stesse parole con l'apostrofo dritto e con quello curvo di Word.
    """
    plain = "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))
    return set(re.findall(r"[a-z]+", plain.casefold()))


# I campi che chiedono l'email istituzionale di chi scrive. Un "@unical" può essere la casella da attivare o da resettare.
INSTITUTIONAL_EMAIL = re.compile(r"(?=.*(e-?mail|posta elettronica))(?=.*(istituzionale|(?<!@)\bunical\b))"
                                 r"(?!.*(responsabile|referente|docente|direttore|tutor|delegat))", re.IGNORECASE)
UNICAL_ADDRESS = re.compile(r"[^@\s]+@([\w-]+\.)*unical\.it", re.IGNORECASE)


def email_note(schema: dict[str, Any], values: dict[str, Any], email: str) -> str:
    """Dice che l'email del profilo è quella istituzionale, se un campo ancora vuoto la chiede.

    Il modello legge {{EMAIL}} e non il dominio, quindi la chiedeva all'utente. Si dice solo qui: detto in ogni modulo, in
    quelli con i "recapiti personali" non scriveva più l'email nemmeno nel campo "E-mail".
    """
    if not UNICAL_ADDRESS.fullmatch(email.strip()):
        return ""
    fields = [item for item in schema.get("fields") or []
              if item.get("type") in ("email", "text") and not item.get("first_row_of")  # in una tabella può essere di altri
              and INSTITUTIONAL_EMAIL.match(" ".join(str(item.get("label") or "").split()))
              and is_empty(values.get(item["id"]))]
    if not fields:
        return ""
    return ("The user's email in #Current user#, {{EMAIL}}, is their institutional address. These fields ask for it, so write it "
            "there with set_field and do not ask the user for it, unless they want another address:\n"
            + "\n".join(describe(item) for item in fields))


def document_note(document: dict | None, first_name: str, last_name: str) -> str:
    """Se nel documento non c'è il nome dell'utente: da solo il modello a volte non nota che è di un'altra persona.

    Dice il fatto, non cosa fare: un documento del delegato va nei campi del delegato senza chiedere niente.
    Bastano il cognome e uno dei nomi: chi si chiama Maria Rosaria nei documenti spesso è solo Maria.
    """
    first, last = words(first_name), words(last_name)
    if not document or not (first or last):
        return ""
    text = words(document.get("text", ""))
    if last <= text and (not first or first & text):
        return ""
    # senza l'ultima frase, con un libretto che non nomina nessuno scriveva "non riporta il tuo nome, non è un problema"
    return (f"The user's name is not in the document «{document.get('name')}»: if the "
            "document names another person, it is about that person, and the rule on data of another person applies. "
            "If it names another person and you have not said it yet, say it once in your answer. If it names "
            "nobody, say nothing about it.")
