"""I dipartimenti, per i prompt degli agenti: il nome in uniTicket ("DiBEST"), il nome esteso e i corsi di studio.

Più della metà delle categorie è di un solo dipartimento: a chi chiede "un certificato di laurea" senza
dire dove studia non si può dare per buona quella del DiBEST. Con l'elenco nel prompt l'assistente
riconosce il dipartimento di una categoria e quello dei corsi che l'utente nomina ("faccio giurisprudenza"
vuol dire DiScAG), e chiede quale dipartimento gli serve. `departments.json` è curato a mano.
"""

import json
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
