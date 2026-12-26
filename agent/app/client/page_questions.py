"""Le domande che l'agente fa alla pagina mentre risponde.

Le richieste già inviate si leggono con la sessione di uniTicket, che resta nel browser: l'agente le chiede dentro la
risposta che sta mandando, e l'estensione le legge e le manda a /extension/answer/<id>. Così si leggono solo quando servono.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from ag_ui.core import CustomEvent, EventType
from ag_ui.encoder import EventEncoder

from .page_document import WAIT

SECONDS = 20.0
# Un commento SSE: chi legge gli eventi lo salta.
STILL_HERE = ": attesa\n\n"
UNAVAILABLE = {"error": "Le richieste dell'utente non si riescono a leggere ora: di' all'utente che le trova nella "
                        "Dashboard di uniTicket, con lo stato e le risposte.", "status": 503}

# Le domande senza ancora una risposta. L'id è casuale: lo conosce solo chi riceve quella conversazione.
_waiting: dict[str, asyncio.Future[dict[str, Any]]] = {}


def receive(question_id: str, answer: dict[str, Any]) -> bool:
    """Falso se nessuno aspetta questa risposta: già arrivata, in ritardo o mai chiesta."""
    waiting = _waiting.pop(question_id, None)
    if waiting is None or waiting.done():
        return False
    waiting.set_result(answer)
    return True


class PageQuestions:
    """Le domande di una sola risposta: `stream` la manda al browser, e in mezzo ci mette quelle fatte con `ask`.

    Se l'agente tace a lungo, per esempio con un modello lento, ogni WAIT secondi parte un commento: dopo 30 secondi di
    silenzio Chrome spegne il service worker, e l'utente vedrebbe un errore al posto della risposta.
    """

    def __init__(self):
        self._out: asyncio.Queue[str | None] = asyncio.Queue()

    async def ask(self, **question: Any) -> dict[str, Any]:
        question_id = uuid4().hex
        _waiting[question_id] = answer = asyncio.get_running_loop().create_future()
        self._out.put_nowait(EventEncoder().encode(
            CustomEvent(type=EventType.CUSTOM, name="page_question", value={"id": question_id, **question})))
        try:
            return await asyncio.wait_for(answer, SECONDS)
        except TimeoutError:
            return UNAVAILABLE
        finally:
            _waiting.pop(question_id, None)

    async def stream(self, answer: AsyncIterator[str]) -> AsyncIterator[str]:
        async def read():
            try:
                async for part in answer:
                    self._out.put_nowait(part)
            finally:
                self._out.put_nowait(None)

        # l'agente si ferma ad aspettare la risposta: la domanda deve partire lo stesso
        reading = asyncio.create_task(read())
        try:
            while True:
                try:
                    part = await asyncio.wait_for(self._out.get(), WAIT)
                except TimeoutError:
                    part = STILL_HERE
                if part is None:
                    break
                yield part
            await reading
        finally:
            reading.cancel()
