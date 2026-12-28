"""Decisione sui candidati della ricerca: il modello stima, il codice decide.

Un modello (Jev) dice quanto è probabile ogni ipotesi: ciascuna categoria candidata,
"nessuna va bene" e "l'utente ha detto troppo poco". Una regola fissa trasforma poi
la stima in una decisione: si prova senza modello e si capisce perché ha deciso così.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum, StrEnum, auto

from ..client.api import TicketCategory

logger = logging.getLogger(__name__)

# Quota che le ipotesi più probabili devono raggiungere insieme.
CONFIDENCE = 0.8
# Le quote sono somme di float: 0,7 + 0,1 fa 0,7999..., che senza un margine non raggiungerebbe 0,8.
TOLERANCE = 1e-9
# Quante categorie si mostrano al massimo all'utente.
MAX_OPTIONS = 5


class Hypothesis(Enum):
    """Le due ipotesi che non sono una categoria: distinte anche dall'azione `Action.NO_MATCH` di una decisione."""

    NO_MATCH = auto()  # nessuna categoria va bene
    NEEDS_INFO = auto()  # l'utente ha detto troppo poco


class Action(StrEnum):
    """Cosa fare dei candidati. È una stringa: va nel risultato del tool per l'LLM e ne torna uguale."""

    # Valori scritti a mano: auto() in uno StrEnum darebbe "propose", mentre il prompt dice "PROPOSE".
    PROPOSE = "PROPOSE"
    ASK = "ASK"
    NO_MATCH = "NO_MATCH"


@dataclass
class Estimate:
    """La stima del modello: le quote di tutte le ipotesi sommano a 1."""

    categories: list[tuple[TicketCategory, float]] = field(default_factory=list)
    no_match: float = 0.0
    needs_info: float = 0.0


class DecisionModel(ABC):
    """L'interfaccia comune dei modelli: Jev oggi, un altro domani, senza toccare il resto."""

    max_candidates: int  # quanti candidati accetta al massimo

    @abstractmethod
    def estimate(self, query: str, candidates: list[TicketCategory]) -> Estimate:
        """Quanto è probabile ogni candidato, che nessuno vada bene e che l'utente abbia detto troppo poco."""


def likely_hypotheses(estimate: Estimate) -> list[TicketCategory | Hypothesis]:
    """Le ipotesi più probabili, prese dalla prima finché insieme non raggiungono la confidenza."""
    hypotheses = [*estimate.categories, (Hypothesis.NO_MATCH, estimate.no_match),
                  (Hypothesis.NEEDS_INFO, estimate.needs_info)]
    hypotheses.sort(key=lambda hypothesis: hypothesis[1], reverse=True)
    likely, total = [], 0.0
    for hypothesis, share in hypotheses:
        if total >= CONFIDENCE - TOLERANCE or share <= 0:
            break
        likely.append(hypothesis)
        total += share
    return likely


def shares(estimate: Estimate) -> str:
    """Le quote per il log, dalla più alta: gli ID dei moduli e le altre due ipotesi, senza quelle sotto l'1%."""
    named = [*((str(category.id), share) for category, share in estimate.categories),
             (Hypothesis.NO_MATCH.name, estimate.no_match), (Hypothesis.NEEDS_INFO.name, estimate.needs_info)]
    named.sort(key=lambda hypothesis: hypothesis[1], reverse=True)
    return ", ".join(f"{name} {share:.2f}" for name, share in named if share >= 0.01)


@dataclass
class Decision:
    """Cosa fare e con quali categorie, dalla più probabile."""

    action: Action
    categories: list[TicketCategory] = field(default_factory=list)
    # In una domanda (ASK): l'ipotesi più probabile è che nessuna categoria vada bene.
    no_match_likely: bool = False
    # In una domanda (ASK): il dubbio tra le ipotesi probabili; None se si sa che serve una categoria, ma non quale.
    doubt: Hypothesis | None = None


def decide(estimate: Estimate) -> Decision:
    """Propone se le ipotesi più probabili sono solo poche categorie, altrimenti chiede o dice che non c'è."""
    likely = likely_hypotheses(estimate)
    categories = [hypothesis for hypothesis in likely if isinstance(hypothesis, TicketCategory)]
    if likely == [Hypothesis.NO_MATCH]:
        return Decision(Action.NO_MATCH)
    only_categories = len(categories) == len(likely)
    if categories and only_categories and len(categories) <= MAX_OPTIONS:
        return Decision(Action.PROPOSE, categories)
    # se l'utente ha detto troppo poco, che nessuna vada bene non si può ancora sapere
    doubt = next((doubt for doubt in (Hypothesis.NEEDS_INFO, Hypothesis.NO_MATCH) if doubt in likely), None)
    # lo stesso modulo in otto dipartimenti si divide la quota: un 9% passa davanti a quasi tutti, ma non è un dubbio
    if sum(share for _, share in estimate.categories) >= CONFIDENCE - TOLERANCE:
        doubt = None
    return Decision(Action.ASK, categories[:MAX_OPTIONS], no_match_likely=likely[:1] == [Hypothesis.NO_MATCH], doubt=doubt)


def stop_asking(decision: Decision, asked: int) -> Decision:
    """Se "nessuna va bene" resta l'ipotesi più probabile anche dopo una domanda, si dice che non c'è.

    `asked` è quante domande sono già state fatte per questa richiesta. In quel caso la categoria giusta,
    se esiste, non è tra i candidati: un'altra domanda sugli stessi non la farebbe comparire.
    """
    if decision.action == Action.ASK and decision.no_match_likely and asked >= 1:
        return Decision(Action.NO_MATCH)
    return decision


def decide_with(model: DecisionModel, query: str, candidates: list[TicketCategory]) -> Decision:
    """La decisione di un modello sui candidati: riceve solo i primi in classifica, quanti ne accetta.

    Se il modello non dà una stima (non risponde, o risponde male) non si può né proporre né escludere:
    si chiede all'utente, con i primi candidati della ricerca.
    """
    sent = candidates[:model.max_candidates]
    try:
        estimate = model.estimate(query, sent)
    except Exception:  # qualunque modello e qualunque guasto: la conversazione non deve cadere
        logger.exception("Il modello di decisione non ha dato una stima: si chiede all'utente")
        return Decision(Action.ASK, sent[:MAX_OPTIONS], doubt=Hypothesis.NEEDS_INFO)
    # senza il testo della richiesta, che può avere dati dell'utente
    logger.info("Stima su %d moduli: %s", len(sent), shares(estimate))
    return decide(estimate)
