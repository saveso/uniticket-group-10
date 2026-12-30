"""Dati e modelli finti condivisi dai test."""

from app.client.api import TicketCategory
from app.decision import DecisionModel, Estimate
from app.guardrail import GuardModel


def make_category(category_id, name="", structure_id=1, description="", structure_name="", url=""):
    return TicketCategory(id=category_id, name=name or f"Categoria {category_id}", structure_id=structure_id,
                    url=url or f"/tickets/{category_id}", description=description,
                    structure_name=structure_name)


# il modulo che si mostra a chi non ha trovato quello che cerca
URP = make_category(431, "Richieste URP", structure_id=90, structure_name="Ufficio Relazioni con il Pubblico (URP)",
                    url="/tickets/new/urp/richieste-urp/")


def ids(categories):
    return [category.id for category in categories]


class FirstCandidateModel(DecisionModel):
    """Modello finto: è sicuro che serva il primo candidato che riceve; senza candidati, che non ci sia."""

    def __init__(self, max_candidates=16):
        self.max_candidates = max_candidates
        self.asked, self.received = "", []

    def estimate(self, query, candidates):
        self.asked, self.received = query, candidates
        if not candidates:
            return Estimate(no_match=1.0)
        return Estimate(categories=[(candidates[0], 1.0)])


class FixedScores(GuardModel):
    """Modello finto per il guardrail: dà sempre le stesse stime, oppure solleva l'errore che riceve."""

    def __init__(self, estimates=None, error=None):
        self.estimates = estimates
        self.error = error
        self.received = None

    def scores(self, text):
        self.received = text
        if self.error:
            raise self.error
        return self.estimates
