"""Il dipartimento dell'utente nella scelta dei moduli.

Molti servizi hanno un modulo per ogni dipartimento, spesso con un titolo diverso: il certificato di iscrizione ce l'hanno
in otto. Nella scheda di un modulo Jev legge solo la sigla della struttura ("DIMES"): non sa che ingegneria informatica è
lì, e se non sa il dipartimento ne sceglie due o tre a caso.
"""

from dataclasses import replace

from ..agents.departments import is_department
from ..client.api import TicketCategory
from .rules import Action, Decision, DecisionModel, Hypothesis, decide_with
from .versions import complete_versions, form_name

# Quanti posti, tra i moduli che Jev valuta, vanno a quelli del dipartimento che la ricerca ha messo più in basso.
RESERVED = 5
# Fin dove si prendono per la prima scelta: quelli più lontani toglierebbero il posto al modulo di un ufficio comune.
# Prima di dire che il dipartimento non ha il modulo si guardano invece tutti i risultati (`own_form`).
NEAR = 50


def decide_for(model: DecisionModel, query: str, candidates: list[TicketCategory], department: str | None) -> Decision:
    """La decisione del modello sapendo il dipartimento dell'utente, o senza se non si sa.

    I moduli degli altri dipartimenti si tolgono se ce n'è almeno uno del suo. Se il suo non c'è restano, perché può
    servirgli proprio quello di un altro ("studio lettere, mi serve aprire la sbarra dei cubi 45B").
    """
    if not department:
        return complete_versions(decide_with(model, query, candidates), candidates, query)
    asked = _with(query, department)
    ordered = _own_within(candidates[:NEAR], department, model.max_candidates)
    decision = decide_with(model, asked, ordered)
    if decision.action == Action.NO_MATCH or decision.no_match_likely:
        # Tra quelli letti non c'è, ma può essere tra i moduli del dipartimento che non ci stavano: il certificato del DIAm
        # era cinquantaduesimo, e a chi lo chiedeva per un tirocinio si diceva che non c'è.
        read = {category.id for category in ordered[:model.max_candidates]}
        if found := _left_out_form(model, asked, candidates, department, read):
            return found
    decision = complete_versions(decision, candidates, asked)
    own = [category for category in decision.categories if _is_of(category, department)]
    # con lo stesso titolo del primo è di sicuro la versione del suo dipartimento: non serve richiederlo al modello
    if _starts_with_another(decision, department) and form_name(decision.categories[0]) not in map(form_name, own):
        return own_form(model, query, candidates, department) or decision
    if not own:
        return decision
    usable = [category for category in decision.categories if not _is_of_another(category, department)]
    return replace(decision, categories=usable)


def own_form(model: DecisionModel, query: str, candidates: list[TicketCategory], department: str) -> Decision | None:
    """Il modulo di quel dipartimento per una richiesta già chiara, o None se non ce l'ha.

    Il modello sceglie solo tra i suoi e quelli degli uffici comuni: in mezzo a quelli degli altri dipartimenti, che
    somigliano di più alla richiesta, il suo finirebbe in fondo, oppure ne uscirebbe uno che non c'entra (il badge).
    """
    usable = [category for category in candidates if not _is_of_another(category, department)]
    if not any(_is_of(category, department) for category in usable):
        return None
    asked, ordered = _with(query, department), _own_within(usable, department, model.max_candidates)
    decision = decide_with(model, asked, ordered)
    if decision.categories and not decision.no_match_likely and _is_of(decision.categories[0], department):
        return Decision(Action.PROPOSE, decision.categories)
    return _left_out_form(model, asked, usable, department, {category.id for category in ordered[:model.max_candidates]})


def _left_out_form(model: DecisionModel, asked: str, candidates: list[TicketCategory], department: str,
                   read: set[int]) -> Decision | None:
    """Il modulo tra quelli del dipartimento che il modello non ha ancora letto, o None se non è nemmeno lì.

    I dipartimenti più grandi ne hanno più di quanti ne stanno in una scelta (il DiBEST 31): prima di dire che non ce l'ha
    si leggono anche gli altri. Ci sono solo i suoi, quindi con un dubbio non se ne mostra nessuno.
    """
    left_out = [category for category in candidates if _is_of(category, department) and category.id not in read]
    for start in range(0, len(left_out), model.max_candidates):
        decision = decide_with(model, asked, left_out[start:])
        if decision.action == Action.PROPOSE:
            return decision
    return None


def forms_of_others(decision: Decision, department: str) -> Decision | None:
    """I moduli degli altri dipartimenti, da mostrare a chi nel suo non ha quello che cerca (dopo `decide_for`).

    None se il suo ce l'ha, se non si sa ancora che cosa serve, o se c'è anche il modulo di un ufficio comune.
    """
    if not _starts_with_another(decision, department) or not all(is_department(c.structure_name) for c in decision.categories):
        return None
    return Decision(Action.PROPOSE, [category for category in decision.categories if not _is_of(category, department)])


def depends_on_department(decision: Decision) -> bool:
    """Se si sa che cosa serve ma non per quale dipartimento: i moduli probabili sono solo di dipartimenti, e diversi."""
    structures = {category.structure_name for category in decision.categories}
    only_forms = decision.action == Action.PROPOSE or decision.doubt is None
    return only_forms and len(structures) > 1 and all(is_department(name) for name in structures)


def _starts_with_another(decision: Decision, department: str) -> bool:
    """Se si sa che cosa serve ma il primo modulo è di un altro dipartimento, anche con il dubbio che nessuno vada bene."""
    clear = decision.action == Action.PROPOSE or not decision.no_match_likely and decision.doubt != Hypothesis.NEEDS_INFO
    return clear and bool(decision.categories) and _is_of_another(decision.categories[0], department)


def _with(query: str, department: str) -> str:
    return f"{query} ({department})"


def _own_within(candidates: list[TicketCategory], department: str, limit: int) -> list[TicketCategory]:
    """I candidati con i moduli del dipartimento tra i primi `limit`, che sono quelli che il modello legge."""
    kept = max(limit - RESERVED, 0)
    lower = candidates[kept:]
    own = [category for category in lower if _is_of(category, department)][:RESERVED]
    return [*candidates[:kept], *own, *(category for category in lower if category not in own)]


def _is_of(category: TicketCategory, department: str) -> bool:
    return category.structure_name.lower() == department.lower()


def _is_of_another(category: TicketCategory, department: str) -> bool:
    """Se è di un altro dipartimento: il modulo di un ufficio comune serve a tutti."""
    return is_department(category.structure_name) and not _is_of(category, department)
