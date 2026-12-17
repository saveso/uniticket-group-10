import json

import httpx2
import pytest
from pytest import approx
from typesafe_sdk import Choice, ChoiceAnswer, TypeSafeAPIResponseValidationError

from app.decision import DecisionModel
from app.decision.jev import NO_API_KEY, JevModel, build_questions, parse_answers
from app.decision.prompts import NONE_OPTION, VAGUE_OPTION
from helpers import make_category

LAUREA = make_category(1, "Certificato di laurea", description="Richiesta del certificato", structure_name="DiBEST")
TASSE = make_category(2, "Pagamento tasse")


def test_jev_gets_one_choice_with_the_candidates_none_and_vague():
    questions = build_questions([LAUREA, TASSE])

    assert list(questions) == ["modulo"]
    assert isinstance(questions["modulo"], Choice)
    assert questions["modulo"].criteria == {
        "M1": {"titolo": "Certificato di laurea", "descrizione": "Richiesta del certificato", "struttura": "DiBEST"},
        "M2": {"titolo": "Pagamento tasse"},
        "NONE": NONE_OPTION,
        "VAGUE": VAGUE_OPTION,
    }


def test_with_one_or_no_candidates_the_choice_still_has_at_least_two_options():
    # l'API rifiuta una scelta senza opzioni: NONE e VAGUE ci sono sempre
    assert list(build_questions([LAUREA])["modulo"].criteria) == ["M1", "NONE", "VAGUE"]
    assert list(build_questions([])["modulo"].criteria) == ["NONE", "VAGUE"]


def test_long_descriptions_are_cut():
    category = make_category(1, description="x" * 1000)

    assert len(build_questions([category])["modulo"].criteria["M1"]["descrizione"]) == 240


def answers(probabilities):
    """La risposta di Jev alla scelta come la dà l'SDK."""
    chosen = max(probabilities, key=probabilities.get, default="")
    return {"modulo": ChoiceAnswer(choice=chosen, confidence=probabilities.get(chosen, 0.0),
                                   probabilities=probabilities)}


def test_the_probabilities_of_the_choice_are_the_estimate():
    estimate = parse_answers(answers({"M1": 0.5, "M2": 0.3, "NONE": 0.15, "VAGUE": 0.05}), [LAUREA, TASSE])

    assert estimate.categories == [(LAUREA, approx(0.5)), (TASSE, approx(0.3))]
    assert estimate.no_match == approx(0.15)
    assert estimate.needs_info == approx(0.05)


def test_rounded_probabilities_are_brought_back_to_one():
    estimate = parse_answers(answers({"M1": 0.6, "NONE": 0.6}), [LAUREA])

    assert estimate.categories == [(LAUREA, approx(0.5))]
    assert estimate.no_match == approx(0.5)


def test_an_option_that_was_not_asked_is_ignored():
    estimate = parse_answers(answers({"M1": 0.5, "M9": 0.5}), [LAUREA])

    assert estimate.categories == [(LAUREA, approx(1))]


def test_without_candidates_the_request_is_vague_or_has_no_match():
    estimate = parse_answers(answers({"NONE": 0.5, "VAGUE": 0.5}), [])

    assert (estimate.categories, estimate.no_match, estimate.needs_info) == ([], approx(0.5), approx(0.5))


def test_a_choice_without_probabilities_is_an_error():
    with pytest.raises(ValueError):
        parse_answers(answers({}), [LAUREA, TASSE])


# Una risposta come la manda Jev, sia TypeSafe sia `autotrust-jev`: l'SDK rifiuta quelle incomplete.
JEV_RESPONSE = {
    "model": "autotrust-jev:35b",
    "usage": {"input_tokens": 431, "output_tokens": 0},
    "answers": {
        "modulo": {"type": "choice", "choice": "M1", "confidence": 0.9,
                   "probabilities": {"M1": 0.9, "NONE": 0.05, "VAGUE": 0.05}},
    },
}


def fake_jev(requests, api_key="", response=JEV_RESPONSE):
    """Un JevModel che non usa la rete: annota le richieste e risponde sempre che M1 è la categoria giusta."""
    def server(request):
        requests.append(request)
        return httpx2.Response(200, json=response)

    return JevModel("http://jev", "autotrust-jev:35b", max_options=16, api_key=api_key,
                    transport=httpx2.MockTransport(server))


def test_jev_receives_the_request_and_the_choice_and_its_answer_becomes_an_estimate():
    requests = []

    estimate = fake_jev(requests).estimate("mi serve il certificato di laurea", [LAUREA])

    assert str(requests[0].url) == "http://jev/v1/systemone"
    assert json.loads(requests[0].content) == {
        "model": "autotrust-jev:35b",
        "state": "Utente: mi serve il certificato di laurea\n",
        "questions": {name: question.model_dump(mode="json") for name, question in build_questions([LAUREA]).items()},
    }
    assert estimate.categories == [(LAUREA, approx(0.9))]


def test_two_of_the_options_are_kept_for_none_and_vague():
    assert fake_jev([]).max_candidates == 14


def test_the_api_key_is_sent_and_without_one_a_placeholder_goes_to_ollama():
    without_key, with_key = [], []

    fake_jev(without_key).estimate("laurea", [LAUREA])
    fake_jev(with_key, api_key="chiave").estimate("laurea", [LAUREA])

    assert without_key[0].headers["authorization"] == f"Bearer {NO_API_KEY}"
    assert with_key[0].headers["authorization"] == "Bearer chiave"


def test_an_incomplete_response_of_jev_is_an_error():
    incomplete = {"answers": {name: answer.model_dump() for name, answer in answers({"M1": 1.0}).items()}}

    with pytest.raises(TypeSafeAPIResponseValidationError):
        fake_jev([], response=incomplete).estimate("laurea", [LAUREA])


def test_jev_is_a_decision_model():
    assert isinstance(fake_jev([]), DecisionModel)
