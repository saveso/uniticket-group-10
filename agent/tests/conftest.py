import pytest

from app import graph
from app.agents import requests
from helpers import FixedScores


@pytest.fixture(autouse=True)
def guardrail_lets_everything_pass(monkeypatch):
    # nei test Jev non c'è: di default il guardrail lascia passare tutto, chi lo vuole provare passa il suo modello
    monkeypatch.setattr(graph, "jev_guard", FixedScores({"caso": 0.0}))
    monkeypatch.setattr(graph, "jev_output_guard", FixedScores({"caso": 0.0}))
    # senza Jev le domande sulle richieste già inviate si riconoscono dalle parole
    monkeypatch.setattr(requests, "jev_requests", FixedScores(error=ConnectionError("nei test Jev non c'è")))
