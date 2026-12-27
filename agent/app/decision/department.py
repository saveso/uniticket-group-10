"""Il dipartimento che l'utente ha nominato, detto a Jev insieme alla richiesta.

Nella scheda di un modulo Jev legge solo la sigla della struttura ("DIMES"): non sa che ingegneria informatica è lì, e
può scegliere il modulo di un altro dipartimento.
"""

from ..agents.departments import departments_in
from ..client.api import TicketCategory

# Quanti posti, tra i moduli che Jev valuta, vanno a quelli del dipartimento che la ricerca ha messo più in basso.
RESERVED = 5


def with_department(query: str, candidates: list[TicketCategory],
                    limit: int) -> tuple[str, list[TicketCategory]]:
    """La richiesta con la sigla del dipartimento, e i candidati con i suoi moduli tra i primi `limit`.

    Se non ne nomina nessuno, o più di uno ("passo da economia a giurisprudenza"), resta tutto com'è.
    """
    named = departments_in(query)
    if len(named) != 1:
        return query, candidates
    kept = max(limit - RESERVED, 0)
    lower = candidates[kept:]
    own = [category for category in lower if category.structure_name.lower() == named[0].lower()][:RESERVED]
    others = [category for category in lower if category not in own]
    return f"{query} ({named[0]})", [*candidates[:kept], *own, *others]
