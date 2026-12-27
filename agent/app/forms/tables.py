"""La prima riga delle tabelle di un modulo, come campi normali.

In una tabella obbligatoria uniTicket mette già nella pagina una riga vuota, con i campi che si chiamano
«tabella-0-colonna». Dando all'agente quei nomi, tutto il resto (set_field, stato del modulo, controlli, dati nascosti,
widget) funziona come per gli altri campi. Una tabella facoltativa non ha righe finché l'utente non ne aggiunge una: resta
a lui, come le righe dopo la prima.
"""

import re
from typing import Any

from ..client.api import FormField, FormSchema


def _first_row(table: FormField) -> list[FormField]:
    # nella pagina una riga non dice quali colonne sono obbligatorie, e di solito lo sono tutte
    unknown = not any(column.required for column in table.fields)
    return [column.model_copy(update={
        "id": f"{table.id}-0-{column.id}",
        "label": f"{table.label}: {column.label}" if column.label else table.label,
        "required": column.required or unknown,
        "first_row_of": table.id,
    }) for column in table.fields]


def with_first_rows(schema: FormSchema) -> FormSchema:
    """Lo schema con la prima riga al posto di ogni tabella obbligatoria."""
    fields = []
    for item in schema.fields:
        fields += _first_row(item) if item.type == "array" and item.required and not item.disabled and item.fields else [item]
    return schema.model_copy(update={"fields": fields})


def _tables(schema: dict[str, Any]) -> set[str]:
    return {item["first_row_of"] for item in schema.get("fields") or [] if item.get("first_row_of")}


def table_note(schema: dict[str, Any]) -> str:
    """Come si compila una tabella, solo nei moduli che ne hanno una obbligatoria: gli altri non cambiano di una parola."""
    if not _tables(schema):
        return ""
    return ("The fields with `first_row_of` in the schema (their id contains `-0-`) are the first row of a table, already "
            "open on the page. They are normal fields: ask for them and fill them with set_field like the others, even if "
            "you cannot fill other tables. You cannot add rows: if the user has more than one entry for the table, write "
            "only the first one and tell them to add the others on the page, with the button «Aggiungi inserimento».")


def with_row_counts(schema: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """I valori con il numero di righe di ogni tabella: senza, per uniTicket la tabella è vuota."""
    counts = {}
    for table in _tables(schema):
        rows = [int(row.group(1)) for key in values if (row := re.match(rf"{re.escape(table)}-(\d+)-", key))]
        counts |= {f"{table}-TOTAL_FORMS": max(rows, default=0) + 1, f"{table}-INITIAL_FORMS": 0}
    return values | counts
