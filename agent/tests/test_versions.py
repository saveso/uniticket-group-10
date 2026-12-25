"""Un modulo che esiste in più dipartimenti: se se ne mostra più di una versione, si mostrano tutte."""

from app.decision.rules import MAX_OPTIONS, Decision
from app.decision.versions import complete_versions, form_name
from helpers import ids, make_category

DISU = make_category(1, "Domanda di riconoscimento esami/cfu - DISU", structure_id=1)
DIMES = make_category(2, "Domanda di riconoscimento esami/cfu - DIMES", structure_id=2)
DISCAG = make_category(3, "Domanda di riconoscimento esami/cfu - DISCAG", structure_id=3)
DICTC = make_category(4, "Domanda di riconoscimento  esami/CFU – DiCTC", structure_id=4)
ERASMUS = make_category(5, "Richiesta Chiusura Erasmus Studio", structure_id=5)
ATTESTATO = make_category(6, "Attestato Esame sostenuto", structure_id=6)
CANDIDATES = [ERASMUS, DISCAG, DISU, DIMES, ATTESTATO, DICTC]


def test_the_name_of_a_form_leaves_out_whose_it_is():
    assert form_name(DISU) == form_name(DICTC) == "domanda di riconoscimento esami/cfu"
    assert form_name(make_category(9, "Attività di tutorato")) == "attivita di tutorato"


def test_the_missing_versions_are_added_after_the_ones_jev_chose():
    decision = complete_versions(Decision("ASK", [DIMES, ATTESTATO, DISCAG], no_match_likely=True), CANDIDATES)

    assert decision == Decision("ASK", [DIMES, DISCAG, DISU, DICTC, ATTESTATO], no_match_likely=True)


def test_one_version_alone_stays_alone():
    # "studio chimica": Jev ha scelto quella del dipartimento dell'utente
    decision = Decision("PROPOSE", [DICTC, ERASMUS])

    assert complete_versions(decision, CANDIDATES) is decision
    assert complete_versions(Decision("NO_MATCH"), CANDIDATES) == Decision("NO_MATCH")


def test_forms_of_one_structure_are_not_versions():
    first, second, other = [make_category(i, f"Incarichi di docenza - DD {i}", structure_id=s)
                            for i, s in ((11, 1), (12, 1), (13, 2))]
    decision = Decision("PROPOSE", [first, second])

    assert complete_versions(decision, [first, second, other]) is decision


def test_the_other_forms_make_room_for_the_versions():
    decision = complete_versions(Decision("PROPOSE", [ERASMUS, DISU, ATTESTATO, DIMES]), CANDIDATES)
    assert ids(decision.categories) == [5, 1, 2, 3, 4]

    many = [make_category(i, f"Domanda di riconoscimento esami/cfu - D{i}", structure_id=i) for i in range(20, 26)]
    decision = complete_versions(Decision("PROPOSE", [ERASMUS, *many[:2]]), many)
    assert ids(decision.categories) == ids(many) and len(many) > MAX_OPTIONS
