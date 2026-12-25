"""Le versioni di uno stesso modulo in più strutture: "Domanda di riconoscimento esami/cfu - DISU", "- DIMES"...

Se l'utente non ha detto il dipartimento Jev dovrebbe dare a tutte la stessa quota, ma non lo fa: qualcuna resta fuori, e
chi studia lì non vede il suo modulo. Il codice le riconosce dal titolo e le mostra tutte.
"""

import re
import unicodedata
from dataclasses import replace

from ..agents.departments import is_department, names_a_department
from ..client.api import TicketCategory
from .rules import Decision

# Quello che segue l'ultimo trattino ("- DISU", "- DD 375 2026") dice di chi è il modulo, non che cosa offre.
OWNER = re.compile(r"\s+[-–]\s+[^-–]+$")


def form_name(category: TicketCategory) -> str:
    """Che cosa offre il modulo: il titolo senza la parte dopo l'ultimo trattino, senza accenti e maiuscole."""
    name = unicodedata.normalize("NFKD", OWNER.sub("", category.name)).encode("ascii", "ignore").decode()
    return " ".join(name.lower().split())


def complete_versions(decision: Decision, candidates: list[TicketCategory], query: str) -> Decision:
    """Aggiunge a un modulo della decisione le versioni delle altre strutture, prese dai candidati.

    Succede in due casi: la decisione ne ha già di almeno due strutture, oppure il modulo è di più dipartimenti e nella
    richiesta non c'è un dipartimento né un corso, quindi quello mostrato l'ha scelto Jev e non l'utente.
    Gli altri moduli restano, anche se si supera MAX_OPTIONS: tra quelli tolti può esserci il modulo giusto.
    """
    said = names_a_department(query)
    # ogni modulo sta dove Jev ha messo la sua prima versione, con quelle aggiunte in fondo
    complete: dict[int, TicketCategory] = {}
    for category in decision.categories:
        name = form_name(category)
        shown = [other for other in decision.categories if form_name(other) == name]
        versions = [*shown, *(other for other in candidates if form_name(other) == name)]
        # "Infermieristica - Tirocinio" e "Infermieristica - Convalida" sono di una struttura sola: non sono versioni
        shared = _structures(versions) > 1 and (
            _structures(shown) > 1 or not said and all(is_department(other.structure_name) for other in versions))
        for version in versions if shared else [category]:
            complete.setdefault(version.id, version)
    return replace(decision, categories=list(complete.values()))


def _structures(categories: list[TicketCategory]) -> int:
    return len({category.structure_id for category in categories})
