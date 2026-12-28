"""I dipartimenti: l'elenco nei prompt, e quelli che il codice riconosce in una richiesta."""

import json

import pytest

from app.agents.departments import DATA_FILE, department_list, departments_in
from app.agents.form_filler import FORM_FILLER_SYSTEM_PROMPT
from app.agents.triage import TRIAGE_SYSTEM_PROMPT


def test_the_triage_prompt_lists_every_department_with_its_full_name_and_courses():
    listed = department_list()

    assert len(listed.splitlines()) == 14
    assert "- DiScAG: Dipartimento di Scienze Aziendali e Giuridiche. Corsi: " in listed
    assert "Giurisprudenza" in listed
    assert TRIAGE_SYSTEM_PROMPT.endswith(listed)


def test_the_form_filler_knows_the_abbreviations_but_not_the_courses():
    """"demacs" nel modulo è "Dipartimento di Matematica e Informatica"; dal corso non deve dedurre il dipartimento."""
    assert "- DeMaCS: Dipartimento di Matematica e Informatica\n" in FORM_FILLER_SYSTEM_PROMPT
    assert "Scienze della Formazione Primaria" not in FORM_FILLER_SYSTEM_PROMPT
    # in fondo al prompt fa ignorare chi chiede un altro servizio: vedi il commento sul prompt
    assert FORM_FILLER_SYSTEM_PROMPT.index("#Departments#") < FORM_FILLER_SYSTEM_PROMPT.index("#Memory#")


@pytest.mark.parametrize("text, named", [
    ("mi serve per il disu", ["DiSU"]), ("Dipartimento di Ingegneria Civile", ["DInCi"]), ("studio chimica", ["CTC"]),
    # vince il nome più lungo: l'"informatica" da sola è del DeMaCS
    ("certificato di laurea, Ingegneria Informatica", ["DIMES"]), ("studio informatica", ["DeMaCS"]),
    # alcuni moduli scrivono "L2 Ing. Informatica"
    ("L2 Ing. Informatica", ["DIMES"]), ("faccio ing chimica", ["DIMES"]), ("l'ing. Rossi", []),
    # il corso è scritto "Chimica e Tecnologia Farmaceutiche (CTF)"
    ("sono iscritta a CTF", ["DFSSN"]), ("Chimica e Tecnologia Farmaceutiche", ["DFSSN"]),
    ("chimica e tecnologie farmaceutiche", ["DFSSN"]),
    ("passo da economia a giurisprudenza", ["DESF", "DiScAG"]),
    # il nome di un esame non è il corso dell'utente
    ("convalida dell'esame di Chimica", []), ("ho l'esame di Analisi Matematica", []),
    ("riconoscimento degli esami di Fisica e Chimica, studio lettere", ["DiSU"]),
    ("vorrei convalidare degli esami", []), ("devo presentarmi fisicamente", []),
    # a "che corso fai?" si risponde con il nome che si usa a voce
    ("faccio medicina", ["DFSSN"]), ("psicologia", ["DiCES"]), ("sono di scienze motorie", ["DiBEST"]),
    ("certificato di laurea, Computer Science", ["DeMaCS"]),
    # "lingue" è di due dipartimenti, "artificial intelligence" è anche il tema di un convegno
    ("faccio lingue", []), ("missione per la Conference on Artificial Intelligence", []),
    ("missione per la Conference on Computer Science, DIMES", ["DIMES"]),
    # l'apostrofo curvo di iPhone e Mac
    ("studio scienze dell’educazione", ["DiCES"])])
def test_a_department_is_named_by_its_abbreviation_its_name_or_a_course(text, named):
    assert departments_in(text) == named


def test_every_name_belongs_to_one_department():
    entries = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    names = [name.lower() for entry in entries.values() for name in (*entry["courses"], *entry.get("also_called", []))]

    assert len(names) == len(set(names))


def test_the_names_used_in_speech_are_not_in_the_prompt():
    assert "Scienze e Tecniche Psicologiche" in department_list()
    assert "Psicologia" not in department_list()
