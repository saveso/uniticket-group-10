"""L'uniTicket originale per provare l'estensione: le impostazioni di sempre, senza le app dell'assistente."""

from uni_ticket_project.settings import *

INSTALLED_APPS = [app for app in INSTALLED_APPS if app != "assistant"]
DATABASES["default"]["NAME"] = "/data/db.sqlite3"
MEDIA_ROOT = "/data/media"
