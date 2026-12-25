"""Le versioni di uno stesso modulo in più strutture: "Domanda di riconoscimento esami/cfu - DISU", "- DIMES"...

Se l'utente non ha detto il dipartimento Jev dovrebbe dare a tutte la stessa quota, ma non lo fa: qualcuna resta fuori, e
chi studia lì non vede il suo modulo. Il codice le riconosce dal titolo e le mostra tutte.
"""

import re
import unicodedata
from dataclasses import replace

from ..client.api import TicketCategory
from .rules import MAX_OPTIONS, Decision

# Quello che segue l'ultimo trattino ("- DISU", "- DD 375 2026") dice di chi è il modulo, non che cosa offre.
OWNER = re.compile(r"\s+[-–]\s+[^-–]+$")


def form_name(category: TicketCategory) -> str:
    """Che cosa offre il modulo: il titolo senza la parte dopo l'ultimo trattino, senza accenti e maiuscole."""
    name = unicodedata.normalize("NFKD", OWNER.sub("", category.name)).encode("ascii", "ignore").decode()
    return " ".join(name.lower().split())


def complete_versions(decision: Decision, candidates: list[TicketCategory]) -> Decision:
    """Se la decisione ha lo stesso modulo di almeno due strutture, aggiunge le versioni che mancano tra i candidati.

    Con una versione sola non cambia nulla: di solito l'utente ha detto il suo dipartimento, e se non l'ha detto lo chiede
    l'assistente. Le versioni si mostrano tutte anche se superano MAX_OPTIONS; il posto lo lasciano gli altri moduli.
    """
    structures: dict[str, set[int]] = {}
    for category in decision.categories:
        structures.setdefault(form_name(category), set()).add(category.structure_id)
    shared = {name for name, found in structures.items() if len(found) > 1}
    if not shared:
        return decision

    # ogni gruppo sta dove Jev ha messo la sua prima versione, con quelle aggiunte in fondo
    complete: dict[int, TicketCategory] = {}
    for category in decision.categories:
        name = form_name(category)
        if name in shared:
            complete |= {other.id: other for other in [*decision.categories, *candidates] if form_name(other) == name}
        else:
            complete[category.id] = category
    room = MAX_OPTIONS - sum(form_name(category) in shared for category in complete.values())
    others = [category.id for category in complete.values() if form_name(category) not in shared]
    dropped = set(others[max(room, 0):])
    return replace(decision, categories=[category for key, category in complete.items() if key not in dropped])
