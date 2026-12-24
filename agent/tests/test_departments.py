"""I dipartimenti nel prompt del triage: l'assistente chiede quale serve, il codice non decide nulla."""

from app.agents.departments import department_list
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
