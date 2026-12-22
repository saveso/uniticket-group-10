import logging
import os
import sys
import time
from threading import Thread

from django.apps import AppConfig
from django.db import connection

logger = logging.getLogger("initial_indexing")
RETRIES = 5
RETRY_SECONDS = 30


def serves_pages() -> bool:
    """Se questo processo è il server: migrate, loaddata, collectstatic, shell e test non indicizzano.

    Prima ogni comando indicizzava tutto, e migrate falliva a metà, quando la tabella c'era ma non tutte le colonne.
    Con l'autoreload runserver gira in due processi: il server è il figlio, che ha RUN_MAIN.
    """
    if os.path.basename(sys.argv[0]) != "manage.py":
        return True  # un server WSGI, come gunicorn
    return sys.argv[1:2] == ["runserver"] and (os.environ.get("RUN_MAIN") == "true" or "--noreload" in sys.argv)


def index_all(upsert, category_ids, retries=RETRIES, wait=RETRY_SECONDS) -> list[int]:
    """Indicizza le categorie e riprova dopo `wait` secondi quelle non riuscite, per esempio con Ollama o Qdrant non
    ancora pronti. Restituisce quelle rimaste fuori."""
    pending = list(category_ids)
    for attempt in range(1, retries + 1):
        failed, cause = [], None
        for category_id in pending:
            try:
                upsert(category_id)
            except Exception as error:
                failed.append(category_id)
                cause = error  # di solito è la stessa per tutte: nel log basta l'ultima
        if not failed:
            return []
        pending = failed
        if attempt < retries:
            logger.warning("Indicizzazione: %d categorie non riuscite, riprovo tra %d s (%r)", len(failed), wait, cause)
            time.sleep(wait)
    logger.error("Indicizzazione: %d categorie non indicizzate dopo %d tentativi: %s", len(pending), retries, pending,
                 exc_info=cause)
    return pending


# WARNING: this is an accrocco.
def _wait_db():
    while True:
        try:
            tables = connection.introspection.table_names()

            required_tables = [
                "uni_ticket_ticketcategory",
            ]

            if all(table in tables for table in required_tables):
                break

        except Exception:
            pass

        time.sleep(3)


class InitialIndexingConfig(AppConfig):
    name = "initial_indexing"
    verbose_name = "Initial ticket indexing"

    def ready(self):
        if serves_pages():
            Thread(target=self.initial_indexing, daemon=True).start()

    def initial_indexing(self):
        _wait_db()

        from ticket_events import orchestrator
        from uni_ticket.models import TicketCategory

        index_all(orchestrator.upsert_category, TicketCategory.objects.values_list("id", flat=True))
