"""Il dipartimento nominato dall'utente: Jev ne riceve la sigla e i moduli, anche se la ricerca li ha messi in basso."""

import pytest

from app.decision.department import with_department
from helpers import ids, make_category

OTHERS = [make_category(i, structure_name="DiBEST") for i in range(1, 15)]
OWN = [make_category(i, structure_name="DIMES") for i in range(21, 28)]
QUERY = "certificato di laurea, ingegneria informatica"


def test_jev_is_told_the_department_of_the_course():
    asked, _ = with_department(QUERY, OTHERS, 14)

    assert asked == f"{QUERY} (DIMES)"


def test_the_forms_of_that_department_are_among_the_ones_jev_reads():
    _, ranked = with_department(QUERY, [*OTHERS, *OWN], 14)

    # i primi nove della ricerca restano dove sono, e nessun modulo si perde
    assert ids(ranked[:14]) == [*range(1, 10), *range(21, 26)]
    assert sorted(ids(ranked)) == ids([*OTHERS, *OWN])


def test_with_few_places_the_forms_of_that_department_come_first():
    _, ranked = with_department(QUERY, [*OTHERS, *OWN], 2)

    assert ids(ranked[:2]) == [21, 22]


@pytest.mark.parametrize("query", ["certificato di laurea", "passo da economia a giurisprudenza"])
def test_nothing_changes_if_the_department_is_not_one(query):
    assert with_department(query, [*OTHERS, *OWN], 14) == (query, [*OTHERS, *OWN])
