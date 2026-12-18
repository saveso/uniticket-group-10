"""L'indirizzo dei file del widget con la loro versione, così il browser non tiene una copia vecchia."""

import hashlib
import os
from functools import lru_cache

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@lru_cache(maxsize=32)
def _digest(path: str, modified: int) -> str:
    # `modified` è nella chiave della cache: se il file cambia, la versione si ricalcola
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()[:12]


def version(name: str) -> str:
    """La versione di un file statico: cambia quando cambia il suo contenuto. Vuota se il file non si trova."""
    path = finders.find(name)
    if not isinstance(path, str):
        return ""
    return _digest(path, os.stat(path).st_mtime_ns)


@register.simple_tag
def versioned_static(name: str) -> str:
    """Come {% static %}, con ?v=<versione> in fondo.

    Il widget si serve sempre allo stesso indirizzo e senza indicazioni di cache: dopo un aggiornamento il browser
    può usare per ore la copia vecchia. Con la versione nell'indirizzo, un file nuovo ha un indirizzo nuovo.
    """
    url = static(name)
    current = version(name)
    return f"{url}?v={current}" if current else url
