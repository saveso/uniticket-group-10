"""Un modulo che esiste in più dipartimenti: se l'utente non ha detto il suo, si mostrano tutte le versioni."""

import pytest

from app.agents.departments import names_a_department
from app.decision.rules import MAX_OPTIONS, Decision
from app.decision.versions import complete_versions, form_name
from helpers import ids, make_category


def version(category_id, department, title="Domanda di riconoscimento esami/cfu"):
    return make_category(category_id, f"{title} - {department.upper()}", structure_id=category_id,
                         structure_name=department)


DISU, DIMES, DISCAG = version(1, "DiSU"), version(2, "DIMES"), version(3, "DiScAG")
DICTC = make_category(4, "Domanda di riconoscimento  esami/CFU – DiCTC", structure_id=4, structure_name="CTC")
ERASMUS = make_category(5, "Richiesta Chiusura Erasmus Studio", structure_id=5)
ATTESTATO = make_category(6, "Attestato Esame sostenuto", structure_id=6)
CANDIDATES = [ERASMUS, DISCAG, DISU, DIMES, ATTESTATO, DICTC]
VAGUE = "vorrei convalidare degli esami"


def test_the_name_of_a_form_leaves_out_whose_it_is():
    assert form_name(DISU) == form_name(DICTC) == "domanda di riconoscimento esami/cfu"
    assert form_name(make_category(9, "Attività di tutorato")) == "attivita di tutorato"


@pytest.mark.parametrize("text, named", [
    ("studio chimica", True), ("mi serve per il disu", True), ("Dipartimento di Ingegneria Civile", True),
    (VAGUE, False), ("mi serve un certificato di laurea", False), ("devo presentarmi fisicamente", False)])
def test_a_department_is_named_by_its_abbreviation_its_name_or_a_course(text, named):
    assert names_a_department(text) is named


def test_the_missing_versions_are_added_after_the_ones_jev_chose():
    decision = complete_versions(Decision("ASK", [DIMES, ATTESTATO, DISCAG], no_match_likely=True), CANDIDATES, VAGUE)

    assert decision == Decision("ASK", [DIMES, DISCAG, DISU, DICTC, ATTESTATO], no_match_likely=True)


def test_one_version_is_completed_only_if_the_user_did_not_name_a_department():
    decision = Decision("PROPOSE", [DICTC, ERASMUS])

    assert ids(complete_versions(decision, CANDIDATES, VAGUE).categories) == [4, 3, 1, 2, 5]
    assert complete_versions(decision, CANDIDATES, f"{VAGUE}, studio chimica") == decision


def test_one_version_of_an_office_is_not_completed():
    # lo stesso titolo in due uffici che non sono dipartimenti: cambia a chi serve, e lo dice la descrizione
    offices = [make_category(i, "Recupero password Esse3", structure_id=i, structure_name=f"Ufficio {i}") for i in (7, 8)]
    decision = Decision("PROPOSE", offices[:1])

    assert complete_versions(decision, offices, "password") == decision


def test_forms_of_one_structure_are_not_versions():
    nursing = [make_category(i, f"Infermieristica - {what}", structure_id=1, structure_name="DFSSN")
               for i, what in ((11, "Convalida esami"), (12, "Tirocinio"))]
    decision = Decision("PROPOSE", nursing[:1])

    assert complete_versions(decision, nursing, VAGUE) == decision


def test_nothing_is_added_when_nothing_would_be_shown():
    for empty in (Decision("NO_MATCH"), Decision("ASK")):
        assert complete_versions(empty, CANDIDATES, VAGUE) == empty


def test_the_other_forms_stay_even_beyond_the_limit():
    decision = Decision("PROPOSE", [ERASMUS, DISU, ATTESTATO, DIMES])

    completed = complete_versions(decision, CANDIDATES, VAGUE).categories

    assert ids(completed) == [5, 1, 2, 3, 4, 6] and len(completed) > MAX_OPTIONS
