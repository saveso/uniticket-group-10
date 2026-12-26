"""L'utente come lo manda l'estensione: con il codice fiscale scritto nella pagina, che da noi Django manda già letto."""

import logging
from typing import Any

logger = logging.getLogger(__name__)


def with_taxpayer_data(user: dict[str, Any]) -> dict[str, Any]:
    """L'utente con i dati ricavati dal codice fiscale (nascita, sesso), come in uniticket/extensions/assistant/context.py.

    Li ricava lo stesso codice (fiscal_code.py), che c'è solo nell'immagine dell'estensione. Un codice che manca o non è
    valido lascia vuoti quei dati, e l'assistente li chiede.
    """
    known = {name: value for name, value in user.items() if name not in ("taxpayer_id", "taxpayer_data")}
    code = user.get("taxpayer_id")
    if not isinstance(code, str) or not code:
        return known
    try:
        from ..fiscal_code import decode_taxpayer_id
    except ImportError:
        logger.error("In questa immagine non c'è chi legge il codice fiscale: va costruita con target extension")
        return known
    return {**known, "taxpayer_data": decode_taxpayer_id(code)}
