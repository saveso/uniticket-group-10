"""Jev, il modello di decisione: non scrive testo, risponde con probabilità a domande tipizzate.

Riceve la richiesta dell'utente e una sola domanda, `modulo`: una scelta tra i candidati (M1, M2...) e
due opzioni in più, `NONE` (nessuna categoria va bene) e `VAGUE` (l'utente ha detto troppo poco).
Le probabilità di una scelta sommano a 1: sono già la stima di tutte le ipotesi.
Le domande sono in inglese, la lingua in cui Jev rende meglio; i dati restano in italiano.

Lo stesso servizio (`POST /v1/systemone`) è offerto da TypeSafe AI e da `autotrust-jev` in Ollama:
si sceglie con JEV_BASE_URL, JEV_MODEL e, solo per TypeSafe, JEV_API_KEY. Lo si chiama con l'SDK di
TypeSafe, che vale per entrambi; l'SDK resta in questo file: il resto dell'agente vede solo una stima.
Quanto aspettare la risposta si sceglie con JEV_TIMEOUT, in secondi.
"""

import os

import httpx2
from typesafe_sdk import Choice, ChoiceAnswer, Question, TypeSafeClient

from ..client.api import TicketCategory
from .prompts import FORM_QUESTION, FORM_RULES, NONE_OPTION, VAGUE_OPTION
from .rules import DecisionModel, Estimate

MAX_DESCRIPTION_CHARS = 240
# Le opzioni della scelta che non sono una categoria.
NONE = "NONE"
VAGUE = "VAGUE"
# L'SDK vuole sempre una chiave; Ollama non la chiede e la ignora.
NO_API_KEY = "ollama"
# Quanto si aspetta la risposta di Jev, in secondi: deve restare tempo all'LLM entro i 150 del proxy Django.
TIMEOUT = 60.0
# Un server che non accetta nemmeno la connessione è spento: non serve aspettarlo quanto una risposta.
CONNECT_TIMEOUT = 5.0


def code(index: int) -> str:
    """I candidati si chiamano M1, M2...: codici brevi al posto dei titoli."""
    return f"M{index + 1}"


def card(category: TicketCategory) -> dict:
    """Quello che Jev legge di una categoria: cosa offre e quale struttura la offre."""
    summary = {"titolo": category.name}
    if category.description:
        summary["descrizione"] = category.description[:MAX_DESCRIPTION_CHARS] #should we really truncate it?
    if category.structure_name:
        summary["struttura"] = category.structure_name
    return summary


def build_questions(candidates: list[TicketCategory]) -> dict[str, Question]:
    """La domanda per Jev: quale candidato serve, oppure nessuno, oppure l'utente ha detto troppo poco."""
    options = {code(index): card(category) for index, category in enumerate(candidates)}
    options |= {NONE: NONE_OPTION, VAGUE: VAGUE_OPTION}
    return {"modulo": Choice(instructions={"question": FORM_QUESTION, "rules": FORM_RULES}, criteria=options)}


def parse_answers(choices: dict[str, ChoiceAnswer], candidates: list[TicketCategory]) -> Estimate:
    """Legge la scelta di Jev come stima: le probabilità arrivano arrotondate, si riportano a somma 1."""
    given = choices["modulo"].probabilities
    by_code = {code(index): category for index, category in enumerate(candidates)}
    # Solo le opzioni chieste: una chiave che Jev si inventa non conta.
    known = {key: given.get(key, 0.0) for key in [*by_code, NONE, VAGUE]}
    total = sum(known.values())
    if total <= 0:
        raise ValueError("Jev non ha dato probabilità alle opzioni")
    categories = [(category, known[key] / total) for key, category in by_code.items()]
    return Estimate(categories, no_match=known[NONE] / total, needs_info=known[VAGUE] / total)


class JevModel(DecisionModel):
    """Chiede la stima a Jev. `max_options` è quante opzioni accetta una scelta: 16 per `autotrust-jev`."""

    def __init__(self, base_url: str, model: str, max_options: int, api_key: str = "",
                 timeout: float = TIMEOUT, transport: httpx2.BaseTransport | None = None):
        self.model = model
        self.max_candidates = max_options - 2  # due opzioni sono NONE e VAGUE
        self.client = TypeSafeClient(api_key=api_key or NO_API_KEY, base_url=base_url,
                                     timeout=httpx2.Timeout(timeout, connect=CONNECT_TIMEOUT), transport=transport)

    def estimate(self, query: str, candidates: list[TicketCategory]) -> Estimate:
        """Manda a Jev la richiesta e la scelta tra i candidati, e ne legge la risposta."""
        response = self.client.system_one(f"Utente: {query}\n", build_questions(candidates), model=self.model)
        return parse_answers(response.choices, candidates)


jev = JevModel(
    base_url=os.getenv("JEV_BASE_URL", "http://host.docker.internal:11434"),
    model=os.getenv("JEV_MODEL", "autotrust-jev:35b"),
    max_options=int(os.getenv("JEV_MAX_CANDIDATES", "16")),
    api_key=os.getenv("JEV_API_KEY", ""),
    timeout=float(os.getenv("JEV_TIMEOUT", TIMEOUT)),
)
