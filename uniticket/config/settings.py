# Import default settings
from uni_ticket_project.settings import *

# Overwrite default settings
ROOT_URLCONF = "assistant.urls"

# Registra i receiver senza sostituire le app configurate da UniTicket e dall'assistente.
INSTALLED_APPS = [
    *INSTALLED_APPS,
    "ticket_events.apps.TicketEventsConfig",
    "initial_indexing.apps.InitialIndexingConfig"
]

# Nel volume uniticket-data: nella cartella del codice, dove li mette uniTicket, sparirebbero con il container.
DATABASES["default"]["NAME"] = "/data/db.sqlite3"
MEDIA_ROOT = "/data/media"
