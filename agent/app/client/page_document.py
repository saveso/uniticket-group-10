"""I documenti che l'utente allega nella chat dell'estensione: nell'uniTicket originale non c'è il nostro Django a leggerli.

Li legge lo stesso codice (uniticket/extensions/assistant/document.py), che c'è solo nell'immagine dell'estensione. Il
file resta in memoria finché si legge, e non si salva.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

logger = logging.getLogger(__name__)

# Chrome spegne il service worker se una risposta tarda 30 secondi, e una scansione può chiederne di più: intanto si
# mandano spazi, che prima di un JSON non contano.
WAIT = 10.0


def read_document(name: str, content: bytes) -> dict[str, Any]:
    """La stessa risposta di Django, con lo stato dentro: quello vero parte prima di aver letto il file."""
    try:
        from .. import document
    except ImportError:
        logger.error("In questa immagine non c'è chi legge i documenti: va costruita con target extension")
        return {"status": 503, "detail": "Per ora non posso leggere i documenti: scrivimi i dati."}
    try:
        return {"status": 200, **document.read_upload(name, content)}
    except document.Unreadable as error:
        return {"status": error.status, "detail": error.detail}
    except Exception:
        logger.exception("Documento non letto")
        return {"status": 500, "detail": "Non riesco a leggere il documento."}


async def document_answer(name: str, content: bytes) -> AsyncIterator[str]:
    reading = asyncio.create_task(asyncio.to_thread(read_document, name, content))
    while not (await asyncio.wait({reading}, timeout=WAIT))[0]:
        yield " "
    yield json.dumps(reading.result())
