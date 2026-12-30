"""Ricerca per significato nel catalogo che manda l'estensione, con lo stesso modello di embedding della ricerca in uniTicket."""

import asyncio
import math
import os
from collections import OrderedDict

import httpx

from .api import SEARCH_RESULTS, TicketCategory

EMBED_MODEL = "snowflake-arctic-embed2"
# Le categorie sono qualche centinaio e uguali per tutti: oltre, si dimenticano quelle usate meno di recente.
MAX_VECTORS = 5000
BATCH = 64


def category_text(category: TicketCategory) -> str:
    """Il testo di una categoria come lo indicizza uniTicket (ticket_events/content.py)."""
    return f"{category.name}\n{category.description or ''}"


def _unit(vector: list[float]) -> list[float]:
    length = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / length for value in vector]


class PageSearch:
    """Ordina le categorie per vicinanza alla richiesta. I vettori delle categorie si calcolano una volta sola."""

    def __init__(self, base_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self._url = base_url
        self._transport = transport
        self._vectors: OrderedDict[str, list[float]] = OrderedDict()
        self._lock = asyncio.Lock()

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        base_url = self._url or os.getenv("EMBED_BASE_URL") or "http://host.docker.internal:11434"
        async with httpx.AsyncClient(timeout=60, transport=self._transport) as client:
            response = await client.post(f"{base_url}/api/embed", json={"model": EMBED_MODEL, "input": texts})
        response.raise_for_status()
        vectors = response.json()["embeddings"]
        if len(vectors) != len(texts):
            raise ValueError("Il modello di embedding non ha risposto per tutti i testi")
        return [_unit(vector) for vector in vectors]

    async def _category_vectors(self, texts: list[str]) -> dict[str, list[float]]:
        # una richiesta alla volta: due chat aperte insieme non calcolano due volte lo stesso catalogo
        async with self._lock:
            missing = [text for text in dict.fromkeys(texts) if text not in self._vectors]
            for start in range(0, len(missing), BATCH):
                batch = missing[start:start + BATCH]
                self._vectors.update(zip(batch, await self._embed(batch)))
            for text in texts:
                self._vectors.move_to_end(text)
            found = {text: self._vectors[text] for text in texts}
            while len(self._vectors) > MAX_VECTORS:
                self._vectors.popitem(last=False)
            return found

    async def rank(self, query: str, categories: list[TicketCategory], top_k: int = SEARCH_RESULTS) -> list[TicketCategory]:
        if not categories:
            return []
        texts = [category_text(category) for category in categories]
        vectors = await self._category_vectors(texts)
        [wanted] = await self._embed([f"query: {query}"])
        scores = {text: sum(a * b for a, b in zip(wanted, vector)) for text, vector in vectors.items()}
        return sorted(categories, key=lambda category: scores[category_text(category)], reverse=True)[:top_k]
