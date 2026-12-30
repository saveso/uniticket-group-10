"""Il dipartimento dell'utente nella scelta dei moduli: detto a Jev, tolti quelli degli altri, e quando va chiesto."""

import pytest

from app.decision import Decision, Estimate
from app.decision.department import decide_for, depends_on_department, forms_of_others
from app.decision.rules import Hypothesis
from helpers import FirstCandidateModel, ids, make_category

OTHERS = [make_category(i, structure_name="DiBEST") for i in range(1, 15)]
OWN = [make_category(i, structure_name="DIMES") for i in range(21, 28)]
QUERY = "certificato di laurea, ingegneria informatica"

DEMACS = make_category(338, "Richiesta di certificato", structure_id=1, structure_name="DeMaCS")
DIBEST = make_category(316, "Richiesta Certificato di Iscrizione", structure_id=2, structure_name="DiBEST")
CTC = make_category(310, "Richiesta certificati di iscrizione e laurea", structure_id=4, structure_name="CTC")
OFFICE = make_category(319, "Certificato Uso Estero", structure_id=3, structure_name="Servizi Didattici")


class Shares(FirstCandidateModel):
    """Modello finto: a ogni domanda usa le quote seguenti, per ID, e dà quello che resta a "nessuna va bene" (o a `rest`)."""

    def __init__(self, *answers, max_candidates=14, rest="no_match"):
        super().__init__(max_candidates=max_candidates)
        self.answers, self.calls, self.rest = list(answers), [], rest

    def estimate(self, query, candidates):
        self.calls.append((query, ids(candidates)))
        shares = self.answers[min(len(self.calls), len(self.answers)) - 1]
        categories = [(category, shares.get(category.id, 0)) for category in candidates]
        return Estimate(categories=categories, **{self.rest: 1 - sum(share for _, share in categories)})


def test_the_model_is_told_the_department_and_reads_its_forms():
    model = Shares({21: 1})

    decide_for(model, QUERY, [*OTHERS, *OWN], "DIMES")

    # i primi nove della ricerca restano dove sono
    assert model.calls == [(f"{QUERY} (DIMES)", [*range(1, 10), *range(21, 26)])]


def test_with_few_places_the_forms_of_the_department_come_first():
    model = Shares({21: 1}, max_candidates=2)

    decide_for(model, QUERY, [*OTHERS, *OWN], "DIMES")

    assert model.calls[0][1] == [21, 22]


def test_without_a_department_the_model_reads_the_search_as_it_is():
    model = Shares({1: 1})

    decide_for(model, "certificato di laurea", [*OTHERS, *OWN], None)

    assert model.calls == [("certificato di laurea", ids(OTHERS))]


def test_the_forms_of_the_other_departments_are_left_out():
    model = Shares({338: 0.69, 316: 0.18})

    assert decide_for(model, QUERY, [DEMACS, DIBEST], "DeMaCS") == Decision("PROPOSE", [DEMACS])
    assert len(model.calls) == 1


def test_a_form_of_a_common_office_is_for_everyone():
    decision = decide_for(Shares({338: 0.4, 316: 0.3, 319: 0.3}), QUERY, [DEMACS, DIBEST, OFFICE], "DeMaCS")

    assert decision == Decision("PROPOSE", [DEMACS, OFFICE])


def test_the_form_of_the_department_is_found_behind_the_similar_ones_of_the_others():
    model = Shares({316: 0.45, 338: 0.27, 310: 0.15}, {338: 0.76})

    decision = decide_for(model, QUERY, [DIBEST, DEMACS, CTC, OFFICE], "DeMaCS")

    assert decision == Decision("PROPOSE", [DEMACS])
    assert model.calls[1] == (f"{QUERY} (DeMaCS)", [338, 319])


def test_before_saying_that_the_department_has_no_form_all_the_results_are_looked_at():
    # la "Richiesta missione" del DIMES era cinquantanovesima per "autorizzazione per trasferta di lavoro"
    offices = [make_category(i, structure_name="Servizi Didattici") for i in range(400, 460)]
    mission = make_category(506, "Richiesta missione", structure_id=5, structure_name="DIMES")
    model = Shares({338: 0.9}, {506: 0.9})

    decision = decide_for(model, "trasferta di lavoro, DIMES", [DEMACS, *offices, mission], "DIMES")

    assert decision == Decision("PROPOSE", [mission])
    # nella prima scelta non c'è: così lontano toglierebbe il posto al modulo di un ufficio comune
    assert model.calls[0][1] == [338, *range(400, 413)]
    assert model.calls[1][1] == [*range(400, 409), 506, *range(409, 413)]


MANY = [make_category(i, structure_id=7, structure_name="DiBEST") for i in range(601, 632)]


class Fails(Shares):
    """Modello finto che non risponde più dalla terza domanda."""

    def estimate(self, query, candidates):
        if len(self.calls) == 2:
            raise TimeoutError
        return super().estimate(query, candidates)


def test_a_large_department_has_all_its_forms_read_before_saying_that_it_has_none():
    # il DiBEST ha 31 moduli: quello per le missioni era quarantanovesimo, e si rispondeva che non ce l'ha
    model = Shares({338: 0.9}, {}, {}, {630: 0.98})
    another_office = make_category(320, "Modulo di delega", structure_id=3, structure_name="Servizi Didattici")

    decision = decide_for(model, "trasferta per un convegno, DiBEST", [DEMACS, OFFICE, *MANY, another_office], "DiBEST")

    assert decision == Decision("PROPOSE", [MANY[29]])
    # la seconda scelta è con gli uffici comuni, poi si leggono solo i suoi, un gruppo alla volta
    assert [read for _, read in model.calls[1:]] == [[319, *range(601, 614)], [*range(614, 628)], [*range(628, 632)]]


def test_the_forms_left_out_are_read_only_until_the_right_one_is_found():
    model = Shares({338: 0.9}, {}, {620: 0.98})

    assert decide_for(model, "trasferta per un convegno, DiBEST", [DEMACS, OFFICE, *MANY], "DiBEST").categories == [MANY[19]]
    assert len(model.calls) == 3


@pytest.mark.parametrize("model", [
    Shares({338: 0.9}, {}, {}),  # non c'è nemmeno tra quelli rimasti fuori
    Shares({338: 0.9}, {}, {620: 0.6}),  # un dubbio non basta per mostrarne uno che non c'entra
    Fails({338: 0.9}, {}),
])
def test_when_not_even_the_forms_left_out_fit_the_first_choice_stays(model):
    decision = decide_for(model, "trasferta per un convegno, DiBEST", [DEMACS, OFFICE, *MANY], "DiBEST")

    assert decision == Decision("PROPOSE", [DEMACS])


CERTIFICATE = make_category(404, "Richiesta Rilascio Certificato", structure_id=6, structure_name="DIAm")
INTERNSHIP = make_category(333, "Richiesta di avvio tirocinio", structure_id=6, structure_name="DIAm")
# il certificato è lontano nella ricerca: la prima scelta non lo legge
FAR = [INTERNSHIP, *(make_category(i, structure_name="Servizi Didattici") for i in range(400, 404)),
       *(make_category(i, structure_name="Servizi Didattici") for i in range(405, 460)), CERTIFICATE]


@pytest.mark.parametrize("first", [
    {},  # nessuno va bene
    {333: 0.3},  # un dubbio, ma è più probabile che nessuno vada bene
])
def test_when_nothing_fits_the_forms_of_the_department_not_read_yet_are_read(first):
    model = Shares(first, {404: 0.9})

    decision = decide_for(model, "certificato per un tirocinio, ingegneria dell'ambiente", FAR, "DIAm")

    assert decision == Decision("PROPOSE", [CERTIFICATE])
    # solo i suoi, e non quello già letto
    assert [read for _, read in model.calls[1:]] == [[404]]


@pytest.mark.parametrize("second", [{}, {404: 0.6}])
def test_when_nothing_fits_and_the_other_forms_do_not_either_the_first_choice_stays(second):
    query = "certificato per un tirocinio, ingegneria dell'ambiente"

    assert decide_for(Shares({}, second), query, FAR, "DIAm") == Decision("NO_MATCH")
    doubt = decide_for(Shares({333: 0.3}, second), query, FAR, "DIAm")
    assert (doubt.action, doubt.categories, doubt.no_match_likely) == ("ASK", [INTERNSHIP], True)


def test_when_nothing_fits_and_all_its_forms_were_read_the_model_is_not_asked_again():
    model = Shares({})

    assert decide_for(model, "certificato, DIMES", [*OWN[:3], OFFICE], "DIMES").action == "NO_MATCH"
    assert len(model.calls) == 1


def test_a_request_that_says_too_little_does_not_read_the_other_forms():
    model = Shares({}, rest="needs_info")

    assert decide_for(model, "un modulo, DIAm", FAR, "DIAm").action == "ASK"
    assert len(model.calls) == 1


def test_another_form_of_the_department_does_not_take_the_place_of_the_one_it_lacks():
    badge = make_category(302, "Richiesta Badge", structure_id=1, structure_name="DeMaCS")

    model = Shares({316: 0.5, 310: 0.2, 302: 0.16}, {302: 0.3, 319: 0.15})

    assert decide_for(model, QUERY, [DIBEST, CTC, badge, OFFICE], "DeMaCS") == Decision("PROPOSE", [DIBEST, CTC, badge])


def test_a_form_of_another_department_stays_if_the_users_has_none():
    barrier = make_category(3, "Abilitazione accesso sbarra cubi 45B", structure_name="DInCi")
    model = Shares({3: 1})

    assert decide_for(model, "aprire la sbarra dei cubi 45B, lettere", [barrier, OFFICE], "DiSU") == Decision("PROPOSE", [barrier])
    # senza moduli del suo dipartimento non c'è niente da richiedere al modello
    assert len(model.calls) == 1


def test_the_form_of_the_department_is_found_even_with_the_doubt_that_none_fits():
    model = Shares({316: 0.37, 310: 0.31}, {338: 0.76})

    assert decide_for(model, QUERY, [DIBEST, CTC, DEMACS], "DeMaCS") == Decision("PROPOSE", [DEMACS])


@pytest.mark.parametrize("shares, rest", [
    ({316: 0.3, 310: 0.1}, "no_match"),  # è più probabile che non vada bene nessuno
    ({316: 0.6}, "needs_info"),
])
def test_a_request_that_is_not_clear_is_not_decided_by_the_department(shares, rest):
    model = Shares(shares, rest=rest)

    decision = decide_for(model, QUERY, [DIBEST, CTC, DEMACS], "DeMaCS")

    assert (decision.action, len(model.calls)) == ("ASK", 1)
    assert forms_of_others(decision, "DeMaCS") is None


BADGE = make_category(302, "Richiesta Badge", structure_id=1, structure_name="DeMaCS")


@pytest.mark.parametrize("decision, others", [
    (Decision("PROPOSE", [DIBEST]), [DIBEST]),
    # il modulo del suo dipartimento che non c'entra non si mostra
    (Decision("ASK", [DIBEST, CTC, BADGE], doubt=Hypothesis.NO_MATCH), [DIBEST, CTC]),
    (Decision("PROPOSE", [DEMACS]), None),
    # quello di un ufficio comune va bene anche per lui
    (Decision("PROPOSE", [DIBEST, OFFICE]), None),
    (Decision("ASK"), None),
])
def test_who_has_no_form_in_the_department_sees_the_ones_of_the_others(decision, others):
    assert forms_of_others(decision, "DeMaCS") == (others and Decision("PROPOSE", others))


def test_the_version_added_by_the_code_counts_as_a_form_of_the_department():
    forms = [make_category(i, f"Riconoscimento esami - {name}", structure_id=i, structure_name=name)
             for i, name in enumerate(["DiSU", "DiScAG", "DFSSN"], start=1)]

    model = Shares({1: 0.5, 2: 0.4})

    assert decide_for(model, "riconoscimento esami, farmacia", forms, "DFSSN") == Decision("PROPOSE", [forms[2]])
    # ha lo stesso titolo: non serve chiedere di nuovo al modello
    assert len(model.calls) == 1


@pytest.mark.parametrize("decision, depends", [
    (Decision("PROPOSE", [DEMACS, DIBEST]), True),
    (Decision("ASK", [DEMACS, DIBEST]), True),  # troppi per proporli
    (Decision("PROPOSE", [DIBEST]), False),
    # il modulo di un ufficio comune può essere quello giusto per tutti
    (Decision("PROPOSE", [DEMACS, DIBEST, OFFICE]), False),
    # non si sa ancora che cosa serve: il dipartimento non basterebbe
    (Decision("ASK", [DEMACS, DIBEST], doubt=Hypothesis.NEEDS_INFO), False),
    (Decision("ASK", [DEMACS, DIBEST], doubt=Hypothesis.NO_MATCH), False),
    (Decision("NO_MATCH"), False),
])
def test_the_department_matters_when_only_departments_have_the_service(decision, depends):
    assert depends_on_department(decision) == depends
