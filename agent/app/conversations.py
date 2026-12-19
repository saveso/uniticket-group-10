"""Le conversazioni salvate: dove stanno, quando si cancellano, cosa se ne rilegge.

Con AGENT_DB_PATH il checkpointer di LangGraph salva ogni conversazione in un file SQLite, nel volume del container:
così sopravvive al riavvio dell'agente e il widget la può riprendere dopo aver ricaricato la pagina. Senza percorso,
come nei test, resta in memoria. Una conversazione non usata da CONVERSATION_DAYS giorni (30 di default) si cancella:
sono dati personali, non si tengono più del necessario.
"""

import logging
import os
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

logger = logging.getLogger(__name__)

DEFAULT_DAYS = 30
DAY = 24 * 60 * 60


def retention_days(env: Mapping[str, str] = os.environ) -> int:
    """Dopo quanti giorni senza usarla una conversazione si cancella: CONVERSATION_DAYS, almeno 1."""
    raw = env.get("CONVERSATION_DAYS", "") or str(DEFAULT_DAYS)
    try:
        days = int(raw)
    except ValueError:
        raise ValueError(f"CONVERSATION_DAYS deve essere un numero di giorni, non {raw!r}") from None
    if days < 1:
        raise ValueError(f"CONVERSATION_DAYS deve essere almeno 1, non {days}")
    return days


class ConversationStore:
    """Il checkpointer delle conversazioni e quando ognuna è stata usata l'ultima volta.

    `conn` è la connessione SQLite del checkpointer; senza, le date d'uso restano in memoria come le conversazioni.
    """

    def __init__(self, checkpointer: Any, conn: Any = None):
        self.checkpointer = checkpointer
        self.conn = conn
        self._last_used: dict[str, float] = {}

    async def setup(self) -> None:
        if self.conn is not None:
            await self.conn.execute("CREATE TABLE IF NOT EXISTS conversation_use "
                                    "(thread_id TEXT PRIMARY KEY, last_used REAL NOT NULL)")
            await self.conn.commit()

    async def touch(self, thread_id: str, now: float | None = None) -> None:
        """Segna che la conversazione è stata usata adesso."""
        now = time.time() if now is None else now
        if self.conn is None:
            self._last_used[thread_id] = now
            return
        await self.conn.execute(
            "INSERT INTO conversation_use (thread_id, last_used) VALUES (?, ?) "
            "ON CONFLICT(thread_id) DO UPDATE SET last_used = excluded.last_used", (thread_id, now))
        await self.conn.commit()

    async def forget_older_than(self, days: int, now: float | None = None) -> list[str]:
        """Cancella le conversazioni non usate da `days` giorni e ritorna i loro id."""
        cutoff = (time.time() if now is None else now) - days * DAY
        if self.conn is None:
            old = [thread_id for thread_id, used in self._last_used.items() if used < cutoff]
        else:
            async with self.conn.execute("SELECT thread_id FROM conversation_use WHERE last_used < ?",
                                         (cutoff,)) as cursor:
                old = [row[0] for row in await cursor.fetchall()]
        for thread_id in old:
            await self.checkpointer.adelete_thread(thread_id)
            if self.conn is None:
                self._last_used.pop(thread_id, None)
            else:
                await self.conn.execute("DELETE FROM conversation_use WHERE thread_id = ?", (thread_id,))
        if self.conn is not None and old:
            await self.conn.commit()
        return old


@asynccontextmanager
async def open_store(path: str = "") -> AsyncIterator[ConversationStore]:
    """Le conversazioni in SQLite nel file `path`, oppure in memoria se il percorso è vuoto."""
    if not path:
        yield ConversationStore(InMemorySaver())
        return
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        await saver.setup()
        store = ConversationStore(saver, saver.conn)
        await store.setup()
        yield store


def shown_messages(messages: list[AnyMessage]) -> list[dict[str, Any]]:
    """Quello che l'utente ha visto in chat, con gli id salvati: i suoi messaggi e i turni dell'assistente.

    Un turno dell'assistente è tutto quello che arriva tra due messaggi dell'utente, come lo mostra il widget: i testi e
    le card dei tool, nell'ordine in cui sono comparsi. I risultati dei tool passano dallo stesso filtro della
    conversazione dal vivo (`browser_result`): il widget rivede solo quello che aveva già ricevuto. Restano fuori le
    istruzioni di sistema e gli argomenti delle chiamate. L'id è quello salvato: il widget lo rimanda con il messaggio
    dopo, e così l'agente riconosce i messaggi che ha già.
    """
    from .ag_ui.agent import browser_result

    results = {message.tool_call_id: message.text for message in messages if isinstance(message, ToolMessage)}
    shown: list[dict[str, Any]] = []
    turn: dict[str, Any] | None = None
    for message in messages:
        if isinstance(message, HumanMessage):
            turn = None
            if message.id and message.text.strip():
                shown.append({"id": message.id, "role": "user", "text": message.text})
        elif isinstance(message, AIMessage):
            parts = [{"type": "text", "text": message.text}] if message.text.strip() else []
            parts += [{"type": "tool", "id": call["id"], "name": call["name"],
                       "result": browser_result(call["name"], results.get(call["id"], ""))}
                      for call in message.tool_calls if call.get("id") and call["id"] in results]
            if not parts or not message.id:
                continue
            if turn is None:
                turn = {"id": message.id, "role": "assistant", "parts": []}
                shown.append(turn)
            turn["parts"] += parts
    return shown
