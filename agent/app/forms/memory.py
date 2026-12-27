"""Quali valori del modulo vanno nella memoria dell'assistente: lo calcola il codice, il modello conferma.

Con la memoria accesa, il form filler dovrebbe ricordare i dati che l'utente dà. Nei test il modello compilava i campi
e dimenticava di chiamare remember: qui il codice riconosce, dai campi appena scritti, i valori che corrispondono a un
dato della memoria e che la memoria non ha ancora, e li elenca nello stato del modulo. Il modello li ricorda, saltando
quelli che non sono davvero dell'utente.
"""

import json
import re
from collections.abc import Callable
from typing import Any

from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage

from ..client.context import MemoryContext, UserContext
from .values import fiscal_code, valid_fiscal_code

# I dati che si possono ricordare: le stesse chiavi di Django (assistant/memory.py).
MEMORY_KEYS = ("cellulare", "email_personale", "indirizzo", "corso", "dipartimento", "carriera_precedente", "matricola",
               "codice_fiscale", "data_di_nascita", "luogo_di_nascita", "struttura_di_afferenza", "qualifica")

# Campi che sembrano un dato della memoria ma sono di altri o d'altro: l'istituto, il tirocinante, il direttore, l'anno
# di corso che cambia ogni anno, le dichiarazioni.
NOT_MINE = re.compile(r"istitu|tirocinant|direttore|delegat|genitor|coniuge|figli|anno di corso|dichiar|classe "
                      r"concorsuale|catalogo|fondo")
# Dal più specifico al più generico: "corso di studio e ateneo precedente carriera" è la carriera precedente, non il
# corso; "dipartimento di afferenza" è la struttura di chi lavora, non il dipartimento di chi studia.
FIELD_KEYS = (
    ("carriera_precedente", re.compile(r"carriera precedente|precedente carriera|ateneo precedente")),
    ("email_personale", re.compile(r"e-?mail|posta elettronica")),
    ("cellulare", re.compile(r"cellulare|telefon")),
    ("codice_fiscale", re.compile(r"codice fiscale")),
    ("matricola", re.compile(r"matricola")),
    ("data_di_nascita", re.compile(r"data di nascita")),
    ("luogo_di_nascita", re.compile(r"(luogo|comune|provincia)( e provincia)? di nascita")),
    ("struttura_di_afferenza", re.compile(r"afferenza")),
    ("dipartimento", re.compile(r"dipartimento")),
    ("corso", re.compile(r"corso di (laurea|studi?)|al corso")),
    ("indirizzo", re.compile(r"indirizzo di residenza|residente in|residenza|^indirizzo$")),
    ("qualifica", re.compile(r"qualifica|ruolo")),
)
# "Dipartimento di Fisica" può essere l'uno o l'altro, secondo il modulo: in un turno si ricorda una volta sola.
TWINS = {"dipartimento": "struttura_di_afferenza", "struttura_di_afferenza": "dipartimento"}
# I pezzi dell'indirizzo che nei moduli hanno un campo loro, subito dopo quello dell'indirizzo.
ADDRESS_PART = re.compile(r"cap|citt[aà]|(comune|provincia)( di residenza)?|via e numero civico|numero civico")
# In un indirizzo dicono solo che pezzo è: "Rende, CAP 87036" non dice niente di più di "Rende 87036".
ADDRESS_LABELS = {"cap", "città", "comune", "provincia", "residente", "residenza", "numero", "civico"}


def memory_key(field: dict, value: str = "") -> str | None:
    """Il dato della memoria che il campo chiede, dall'etichetta o dal nome; None se non ne chiede uno.

    Il valore serve quando il nome non basta: "Struttura di appartenenza" elenca dipartimenti, direzioni e servizi, e in
    "Cell / Tel / Email" un numero di telefono non è un'email.
    """
    text = " ".join(f"{field.get('label') or ''} {field.get('id') or ''}".lower().replace("_", " ").split())
    if field.get("first_row_of") or NOT_MINE.search(text):  # le righe di una tabella sono spesso di altre persone
        return None
    if "struttura di appartenenza" in text and value.casefold().startswith("dipartimento"):
        return "dipartimento"
    for key, pattern in FIELD_KEYS:
        if pattern.search(text):
            if key == "email_personale" and value and "@" not in value:
                continue
            # "luogo e provincia di residenza" è solo una parte dell'indirizzo
            if key == "indirizzo" and re.search(r"provincia|luogo|\bcap\b|comune|citt", text):
                return None
            return key
    return None


def plain(value: Any) -> str:
    return " ".join(str(value).split()).casefold()


def from_profile(key: str, value: Any, user: UserContext) -> bool:
    """Se il dato lo dà già il profilo di uniTicket, che vale più della memoria."""
    taxpayer = user.taxpayer_data
    if key == "codice_fiscale":
        return taxpayer is not None
    if key in ("data_di_nascita", "luogo_di_nascita"):
        return taxpayer is not None
    if key == "matricola":
        return bool(user.identifier)
    if key == "email_personale":
        return plain(value) == plain(user.email)
    return False


def to_remember(schema: dict, values: dict[str, Any], user: UserContext,
                remembered_now: dict[str, list[str]] | None = None) -> list[tuple[str, str, str]]:
    """I valori del modulo da ricordare: (chiave, valore, etichetta del campo), uno per chiave.

    Solo quelli che corrispondono a un dato della memoria, che la memoria non ha già (uguale o dentro il valore
    ricordato), che il profilo non dà, e che non sono stati ricordati in questo turno (`remembered_now`). Un codice
    fiscale solo se è valido.
    """
    memory = user.memory.values if user.memory else {}
    remembered_now = remembered_now or {}
    found: dict[str, tuple[str, str, str]] = {}
    for field in schema.get("fields") or []:
        value = values.get(field.get("id"))
        text = " ".join(str(value or "").split())
        key = memory_key(field, text)
        if key is None or key in found or not text or isinstance(value, (bool, list, dict)) or from_profile(key, text, user):
            continue
        # la via ricordata da sola, quando CAP e città non erano ancora scritti: si completa, una volta sola per turno
        bare = (key == "indirizzo" and plain(memory.get(key, "")) == plain(text) and len(remembered_now.get(key, [])) < 2
                and rest_of_address(schema, values, text))
        # "Rende" nel campo "Residente in" è un pezzo dell'indirizzo ricordato, non un indirizzo nuovo
        if not bare and (key in remembered_now or plain(text) in plain(memory.get(key, ""))):
            continue
        if plain(text) in map(plain, remembered_now.get(TWINS.get(key), [])):
            continue
        if key == "codice_fiscale":
            if not valid_fiscal_code(text):
                continue
            text = fiscal_code(text)
        found[key] = (key, text, " ".join(str(field.get("label") or field.get("id")).split()))
    return list(found.values())


def rest_of_address(schema: dict, values: dict[str, Any], address: str) -> list[str]:
    """CAP, città, provincia e via scritti nei campi subito dopo quello dell'indirizzo, se l'indirizzo non li dice già.

    Li mette insieme il codice perché il modello può non leggere l'indirizzo: vede un segnaposto, e non sa cosa manca.
    """
    fields = iter(schema.get("fields") or [])
    for field in fields:
        if plain(values.get(field.get("id")) or "") == plain(address) and memory_key(field, address) == "indirizzo":
            break
    parts = []
    for field in fields:
        if not ADDRESS_PART.fullmatch(plain(field.get("label") or field.get("id")).rstrip(" :*")):
            break
        value = values.get(field.get("id"))
        part = "" if isinstance(value, (bool, list, dict)) else " ".join(str(value or "").split())
        if part and not re.search(rf"(?<!\w){re.escape(part)}(?!\w)", address, re.IGNORECASE):
            parts.append(part)
    return parts


def whole_address(schema: dict | None, values: dict[str, Any] | None, said: str) -> str:
    """L'indirizzo da ricordare: quello del modulo con tutti i suoi pezzi, se `said` ne è solo una parte; se no `said`.

    Il modello legge un segnaposto al posto della via scritta a mano, e ricopiando i pezzi una volta l'ha saltata.
    """
    schema, values = schema or {}, values or {}
    street = next((" ".join(str(value).split()) for field in schema.get("fields") or []
                   if isinstance(value := values.get(field.get("id")), str) and value.strip()
                   and memory_key(field, value) == "indirizzo"), "")
    rest = rest_of_address(schema, values, street) if street else []
    whole = ", ".join([street, *rest])

    def words(text: str) -> set[str]:
        return {word for word in re.findall(r"\w+", text.casefold()) if len(word) > 2 or word.isdigit()}

    return whole if rest and words(said) - (ADDRESS_LABELS - words(whole)) < words(whole) else said


def done_in_turn(messages: list[AnyMessage] | None, tool: str) -> list[dict]:
    """I risultati riusciti di un tool in questo turno, dopo l'ultimo messaggio dell'utente, dal primo all'ultimo."""
    results = []
    for message in reversed(list(messages or [])):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, ToolMessage) and message.name == tool:
            try:
                result = json.loads(message.text)
            except ValueError:
                continue
            if isinstance(result, dict) and result.get("ok") is True:
                results.append(result)
    return results[::-1]


def remembered_in_turn(messages: list[AnyMessage] | None) -> dict[str, list[str]]:
    """I dati che remember ha già ricordato in questo turno, con i valori nell'ordine in cui li ha scritti."""
    remembered: dict[str, list[str]] = {}
    for result in done_in_turn(messages, "remember"):
        if isinstance(result.get("key"), str):
            remembered.setdefault(result["key"], []).append(str(result.get("value", "")))
    return remembered


def memory_now(memory: MemoryContext | None, messages: list[AnyMessage] | None) -> MemoryContext | None:
    """La memoria con quello che è successo in questo turno: il widget la rimanda aggiornata solo al messaggio dopo."""
    if memory is None:
        return None
    if switched := done_in_turn(messages, "set_memory"):
        enabled = switched[-1].get("enabled") is True
        memory = MemoryContext(enabled=enabled, asked=True, values=memory.values if enabled else {})
    remembered = {key: values[-1] for key, values in remembered_in_turn(messages).items()}
    return memory.model_copy(update={"values": {**memory.values, **remembered}}) if memory.enabled else memory


def memory_note(schema: dict, values: dict[str, Any], user: UserContext, remembered_now: dict[str, list[str]],
                hide: Callable[[str], str] = str) -> str:
    """La parte dello stato del modulo sulla memoria: cosa ricordare adesso, o la domanda da fare. Vuota se niente.

    `hide` dà il valore come lo può leggere il modello: un segnaposto, se è un dato delicato scritto a mano nella pagina.
    """
    memory = user.memory
    if memory is None:
        return ""
    pending = to_remember(schema, values, user, remembered_now)
    if not pending:
        return ""
    whole = {key: [value, *(rest_of_address(schema, values, value) if key == "indirizzo" else [])]
             for key, value, _ in pending}
    lines = "\n".join(f"- {key} = {', '.join(map(hide, whole[key]))} (field «{label}»)" for key, _, label in pending)
    if memory.enabled:
        return ("#Memory#\nMemory is on and it does not have these values of the form yet. Call remember now for each "
                "one that is the user's own data, and skip the ones that are not:\n" + lines)
    if not memory.asked:
        return ("#Memory#\nMemory is off and the user was never asked about it. The form has data that memory could "
                "keep:\n" + lines + "\nEnd your answer by asking once whether you should remember their data for "
                "the next forms, with the quick replies \"Sì, ricordali\" and \"No, grazie\".")
    return ""
