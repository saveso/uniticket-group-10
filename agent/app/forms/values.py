"""Controlla e converte i valori dei campi: quello che il modulo e il browser accettano davvero."""

import json
import re
from datetime import datetime
from typing import Any

from ..client.api import FormField


def _is_scalar(item: Any) -> bool:
    return isinstance(item, (str, int, float)) and not isinstance(item, bool)


# Una data e un'ora d'esempio: mostrano al modello i formati del campo meglio dei codici di strftime.
SAMPLE_MOMENT = datetime(2026, 12, 31, 9, 30)
# Come legge le date un <input type="date">, il campo data delle pagine di uniTicket (widgets/date.html di
# bootstrap_italia_template): un valore in un altro formato viene scartato e il campo resta vuoto.
DATE_INPUT_FORMAT = "%Y-%m-%d"
# I numeri come li legge un campo numerico del browser: "3,5" o "tre" li scarta e il campo resta vuoto.
_INTEGER = re.compile(r"-?\d+")
_NUMBER = re.compile(r"-?(\d+(\.\d+)?|\.\d+)([eE][-+]?\d+)?")


def _plain(text: Any) -> str:
    """Un'opzione senza gli spazi in più. Alcune di uniTicket iniziano con un a capo, e il modello lo scrive "\\r\\n"."""
    return " ".join(re.sub(r"\\+[rnt]", " ", str(text)).split())


def _listed(value: Any) -> Any:
    """La lista che il modello a volte scrive come testo, '["Mac OS"]'; ogni altro valore resta com'è."""
    if isinstance(value, str) and value.lstrip().startswith("["):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def _choice_values(field: FormField, values: list[Any]) -> tuple[list[Any], dict | None]:
    """Ripristina gli spazi delle opzioni originali e rifiuta valori estranei o ambigui.

    Le opzioni hanno valore ed etichetta: il modello passa spesso l'etichetta, che il widget non sa applicare.
    """
    choices = getattr(field, "constraints", {}).get("choices")
    if not isinstance(choices, list):
        return values, None
    options = [choice for choice in choices if isinstance(choice, dict) and "value" in choice]
    allowed = {str(option["value"]) for option in options}
    resolved = []
    for item in values:
        if isinstance(item, str) and item not in allowed:
            matches = {str(option["value"]) for option in options
                       if _plain(option["value"]) == _plain(item)}
            if len(matches) == 1:
                item = matches.pop()
        resolved.append(item)
    values = resolved
    invalid = [item for item in values if str(item) not in allowed]
    if not invalid:
        return values, None
    return values, {
        "error": (
            f"Valori non ammessi per il campo '{field.id}': {invalid}. "
            "Usa il valore (value) di una delle opzioni, non la sua etichetta (label)."
        ),
        "allowed_values": [{"value": option["value"], "label": option.get("label")} for option in options],
    }


def _parses(value: str, input_format: str) -> bool:
    try:
        datetime.strptime(value.strip(), input_format)
    except ValueError:
        return False
    return True


def field_value(field: FormField, value: Any) -> tuple[Any, dict | None]:
    """Il valore come lo applica il widget, o l'errore da dare al modello se il campo non può prenderlo.

    None svuota sempre il campo. Una scelta deve essere tra le opzioni; una scelta multipla vuole una lista
    (un valore singolo diventa una lista di un elemento); una casella vuole true o false; date e ore devono
    essere in uno dei formati che il modulo accetta, e una data passa in aaaa-mm-gg se il modulo accetta anche
    quello; un numero va scritto con le cifre e il punto per i decimali; un allegato lo aggiunge solo l'utente, nella
    pagina; di una tabella si scrivono le celle.
    """
    if value is None:
        return None, None
    if field.type == "multiple_choice":
        value = _listed(value)
        values = [value] if _is_scalar(value) else value
        if not isinstance(values, list) or not all(_is_scalar(item) for item in values):
            return value, {"error": f"Il campo '{field.id}' vuole una lista di valori."}
        return _choice_values(field, values)
    if field.type == "choice":
        if not _is_scalar(value):
            return value, {"error": f"Il campo '{field.id}' vuole un solo valore."}
        values, error = _choice_values(field, [value])
        return values[0], error
    if field.type == "boolean":
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            value = value.strip().lower() == "true"
        if not isinstance(value, bool):
            return value, {"error": f"Il campo '{field.id}' è una casella: usa true o false."}
        return value, None
    if field.type in ("date", "datetime", "time"):
        formats = getattr(field, "constraints", {}).get("input_formats")
        if value == "" or not isinstance(formats, list) or not formats:
            return value, None
        read_with = next((item for item in formats if isinstance(value, str) and _parses(value, item)), None)
        if read_with is not None:
            if field.type == "date" and DATE_INPUT_FORMAT in formats:
                return datetime.strptime(value.strip(), read_with).strftime(DATE_INPUT_FORMAT), None
            return value, None
        examples = [SAMPLE_MOMENT.strftime(item) for item in formats]
        return value, {
            "error": f"Il campo '{field.id}' vuole un valore in uno di questi formati, come negli esempi: {examples}."
        }
    if field.type in ("integer", "number"):
        integer = field.type == "integer"
        text = "" if isinstance(value, bool) else str(value).strip()
        if value == "" or (_INTEGER if integer else _NUMBER).fullmatch(text):
            return text, None
        written = "un numero intero scritto con le cifre, come 3" if integer else (
            "un numero scritto con le cifre e il punto per i decimali, come 3.5")
        return value, {"error": f"Il campo '{field.id}' vuole {written}."}
    if field.type == "file":
        return value, {
            "error": f"Il campo '{field.id}' è un allegato: l'assistente non può caricarlo, lo aggiunge l'utente."
        }
    if field.type == "array":
        return value, {
            "error": f"Il campo '{field.id}' è una tabella: si scrive nelle sue celle, con gli id che hanno nello schema. "
                     "Una tabella di soli allegati la compila l'utente nella pagina."
        }
    return value, None


def canonical_values(schema: dict, values: dict[str, Any]) -> dict[str, Any]:
    """I valori del modulo con le opzioni scritte come nello schema, cioè come le confronta uniTicket.

    Alcune opzioni iniziano con un a capo: nello schema è "\\r\\n", ma la pagina lo rimanda come "\\n", perché il
    browser toglie il "\\r". Senza questo il controllo di uniTicket direbbe che l'opzione scelta non esiste.
    Un valore che non corrisponde a una sola opzione resta com'è.
    """
    fields = {item.get("id"): item for item in schema.get("fields") or [] if isinstance(item, dict)}

    def canonical(item: dict | None, value: Any) -> Any:
        choices = ((item or {}).get("constraints") or {}).get("choices")
        if not isinstance(value, str) or not isinstance(choices, list):
            return value
        options = [str(choice["value"]) for choice in choices if isinstance(choice, dict) and "value" in choice]
        if value in options:
            return value
        matches = [option for option in options if _plain(option) == _plain(value)]
        return matches[0] if len(matches) == 1 else value

    return {
        key: [canonical(fields.get(key), item) for item in value] if isinstance(value, list)
        else canonical(fields.get(key), value)
        for key, value in values.items()
    }


def fiscal_code(value: Any) -> str:
    """Un codice fiscale come si scrive: senza spazi e in maiuscolo."""
    return "".join(str(value).split()).upper()


def valid_fiscal_code(value: Any) -> bool:
    """Se il valore è un codice fiscale valido, carattere di controllo compreso."""
    from codicefiscale import codicefiscale

    return codicefiscale.is_valid(fiscal_code(value))


def asks_fiscal_code(field: FormField) -> bool:
    """Se il campo chiede un codice fiscale, dal nome o dall'etichetta."""
    text = f"{field.id} {field.label}".lower().replace("_", " ")
    return "codice fiscale" in text


def is_empty(value: Any) -> bool:
    """Un campo senza valore: vuoto, non spuntato o senza opzioni scelte."""
    return value is None or value is False or value == "" or value == []


def as_text(value: Any) -> Any:
    """Il valore da confrontare: il browser rimanda testi, l'agente può aver scritto numeri o booleani."""
    if isinstance(value, list):
        return sorted(str(as_text(item)) for item in value)
    if isinstance(value, bool):
        return str(value).lower()
    return str(value).strip()
