"""I dipartimenti, per i prompt degli agenti: il nome in uniTicket ("DiBEST"), il nome esteso e i corsi di studio.

Più della metà delle categorie è di un solo dipartimento: a chi chiede "un certificato di laurea" senza
dire dove studia non si può dare per buona quella del DiBEST. Con l'elenco nel prompt l'assistente
riconosce il dipartimento di una categoria e quello dei corsi che l'utente nomina ("faccio giurisprudenza"
vuol dire DiScAG), e chiede quale dipartimento gli serve. `departments.json` è curato a mano: `also_called` sono i nomi
che si usano a voce ("medicina"), solo se sono di un dipartimento solo ("lingue" no) e dicono più spesso il corso che il
tema di un convegno ("artificial intelligence" no). Servono al codice, nei prompt non vanno.
"""

import json
import re
from functools import cache
from pathlib import Path

DATA_FILE = Path(__file__).with_name("departments.json")


def department_list() -> str:
    """Un dipartimento per riga: "- DiBEST: Dipartimento di Biologia, Ecologia e Scienze della Terra. Corsi: ..."."""
    entries = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return "\n".join(f"- {name}: {entry['full_name']}. Corsi: {', '.join(entry['courses'])}."
                     for name, entry in entries.items())


def department_names() -> str:
    """Solo sigla e nome esteso, per il form filler: molti moduli hanno il nome esteso e gli utenti scrivono la sigla.

    Senza i corsi, perché non deduca il dipartimento dal corso: nel modulo va quello che dice l'utente.
    """
    entries = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return "\n".join(f"- {name}: {entry['full_name']}" for name, entry in entries.items())


def is_department(structure_name: str) -> bool:
    """Se la struttura è un dipartimento: uniTicket ne scrive la sigla come nell'elenco, a volte con altre maiuscole."""
    return structure_name.lower() in {name.lower() for name in json.loads(DATA_FILE.read_text(encoding="utf-8"))}


@cache
def _names() -> dict[str, str]:
    """Ogni modo di dire un dipartimento, in minuscolo, con la sua sigla: la sigla stessa, il nome esteso, i corsi anche a voce.

    "Scienze della Formazione Primaria (SFP)" si dice anche senza la parentesi, o con le sole lettere tra parentesi.
    """
    entries = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {form.lower(): key for key, entry in entries.items()
            for name in (key, entry["full_name"], entry["full_name"].removeprefix("Dipartimento di "), *entry["courses"],
                         *entry.get("also_called", []))
            for form in (name, *re.split(r"\s*[()]", name)) if form}


@cache
def _said() -> re.Pattern:
    # i nomi lunghi per primi: "Ingegneria Informatica" è del DIMES, non l'"Informatica" del DeMaCS
    name = "(?:" + "|".join(re.escape(name) for name in sorted(_names(), key=len, reverse=True)) + r")(?!\w)"
    # il nome di un esame non dice dove studia l'utente: "l'esame di Fisica", "gli esami di Fisica e Chimica"
    exam = rf"\besam[ei](?: di)? {name}(?: e {name})*|\banalisi matematica\b"
    # e nemmeno il tema di un convegno
    topic = rf"\b(?:conference|workshop|symposium) on {name}"
    return re.compile(rf"{exam}|{topic}|\b(?P<department>{name})", re.IGNORECASE)


def departments_in(text: str) -> list[str]:
    """Le sigle dei dipartimenti nominati nel testo, anche solo con un loro corso: "studio chimica" vuol dire CTC.

    Guarda le parole, non il senso: anche "assistenza informatica" vale come DeMaCS.
    """
    # iPhone e Mac scrivono "dell’educazione", con l'apostrofo curvo
    text = text.replace("’", "'")
    # di "ing. informatica" si riconoscerebbe solo "informatica", che è del DeMaCS
    text = re.sub(r"\bing\b\.?\s*", "ingegneria ", text, flags=re.IGNORECASE)
    named = (said["department"] for said in _said().finditer(text))
    return list(dict.fromkeys(_names()[name.lower()] for name in named if name))
