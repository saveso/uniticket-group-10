"""I dati personali che si riconoscono dalla forma, di chiunque siano: IBAN, codice fiscale, email, documento, matricola, telefono.

Del proprio utente il codice sa già i valori (privacy.py); qui si trovano quelli che scrive in chat o dà in un documento.
"""

import re
from collections.abc import Callable

# Prima di un numero non ci deve essere un altro pezzo: "14/09/3471234567" o un indirizzo web non sono un telefono.
START, END = r"(?<![\w/=-])(?<!\d[.,])", r"(?![\w/=]|[.,-]\d)"
IBAN = re.compile(r"(?<!\w)(?:IT\s?\d{2}\s?[A-Z](?:\s?\d){10}(?:\s?[0-9A-Z]){12}|[A-Z]{2}\d{2}(?:\s?[0-9A-Z]{4}){3,7}"
                  r"(?:\s?[0-9A-Z]{1,3})?)(?!\w)", re.IGNORECASE)
# Le lettere al posto delle cifre sono quelle dell'omocodia.
FISCAL_CODE = re.compile(r"(?<!\w)[A-Z]{6}[\dLMNP-V]{2}[A-EHLMPR-T][\dLMNP-V]{2}[A-Z][\dLMNP-V]{3}[A-Z](?!\w)", re.IGNORECASE)
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Carta d'identità elettronica (CA12345AB), di carta (AV 1234567) e passaporto (YA1234567).
ID_DOCUMENT = re.compile(r"(?<![\w/-])(?:[A-Za-z]{2}\d{5}[A-Za-z]{2}|[A-Za-z]{2}\d{7}|[A-Z]{2} \d{7})(?![\w/-])")
# Una matricola è un numero come un altro: la dice la parola che la precede.
STUDENT_NUMBER = re.compile(r"\bmatr(?:icola\b|\.)(?:\s*(?:[:=°.-]|\(|è|e'|(?:n|nr|num|numero|studente|dipendente|universitaria|della?|del)\b))*"
                            r"\s*(\d{4,8})(?!\w)", re.IGNORECASE)
MOBILE = r"(?:(?:\+|00)39[\s.-]?)?3\d{2}[\s./-]?(?:\d{6,7}|\d{3}[\s.-]?\d{3,4}|\d{2}[\s.-]\d{2}[\s.-]\d{2,3})"
LANDLINE = r"(?:(?:\+|00)39[\s.-]?)?0[1-9]\d{0,2}[\s./-]?\d{3}(?:[\s.-]?\d){3,5}"
ABROAD = r"\+(?!39)[1-9](?:[\s.-]?\d){7,13}"
PHONE = re.compile(rf"{START}(?:{MOBILE}|{LANDLINE}|{ABROAD}){END}")


def phone(text: str) -> str:
    """Il numero come lo accetta un campo numerico: senza spazi e senza il prefisso italiano."""
    return re.sub(r"^(\+|00)39(?=\d{8,})", "", re.sub(r"[\s./()-]", "", text))


def _together(text: str) -> str:
    return "".join(text.split()).upper()


def _is_iban(text: str) -> bool:
    """Uno italiano si nasconde anche se è scritto male; per gli altri la forma è troppo comune e devono tornare i conti."""
    code = _together(text)
    return code.startswith("IT") or int("".join(str(int(char, 36)) for char in code[4:] + code[:4])) % 97 == 1


def _is_phone(text: str) -> bool:
    digits = re.sub(r"\D", "", phone(text))
    return not digits.startswith("0") or 9 <= len(digits) <= 11


# Nome del segnaposto, forma, come si scrive il valore in un campo, controllo. In ordine: un IBAN contiene altri numeri.
SHAPES: tuple[tuple[str, re.Pattern, Callable[[str], str], Callable[[str], bool]], ...] = (
    ("IBAN", IBAN, _together, _is_iban),
    ("CODICE_FISCALE", FISCAL_CODE, _together, bool),
    ("EMAIL", EMAIL, str, bool),
    ("NUMERO_DOCUMENTO", ID_DOCUMENT, _together, bool),
    ("MATRICOLA", STUDENT_NUMBER, str, bool),
    ("TELEFONO", PHONE, phone, _is_phone),
)


def replace_shapes(text: str, name_for: Callable[[str, str], str | None]) -> str:
    """Il testo con al posto di ogni dato riconosciuto quello che dice `name_for(tipo, valore)`; None lo lascia com'è."""
    for kind, pattern, clean, valid in SHAPES:
        def change(match: re.Match, kind=kind, clean=clean, valid=valid) -> str:
            group = match.lastindex or 0
            if not valid(match[group]) or (name := name_for(kind, clean(match[group]))) is None:
                return match[0]
            start, end = (edge - match.start() for edge in match.span(group))
            return match[0][:start] + name + match[0][end:]
        text = pattern.sub(change, text)
    return text
