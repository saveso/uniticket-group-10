"""Le tabelle di un modulo: ogni cella è un campo normale, con il nome che ha nella pagina, «tabella-riga-colonna».

Dando all'agente quei nomi, tutto il resto (set_field, stato del modulo, controlli, dati nascosti, widget) funziona come per
gli altri campi. Una tabella obbligatoria ha già nella pagina la prima riga, vuota: le sue celle stanno nello schema come gli
altri campi. Una facoltativa non ha righe: le celle della prima restano dentro la tabella, e si usano solo se servono. Le
righe che mancano le apre il widget (widget/src/django/table-rows.ts) quando deve scriverci.
"""

import re
from typing import Any

from ..client.api import FormField, FormSchema
from .values import is_empty

# Come nel widget: oltre, un errore del modello riempirebbe la pagina di righe. Le altre le aggiunge l'utente.
MAX_ROWS = 10


def with_first_rows(schema: FormSchema) -> FormSchema:
    """Lo schema con le celle della prima riga al posto di ogni tabella obbligatoria, e dentro quelle facoltative."""
    fields = []
    for item in schema.fields:
        if item.type != "array" or item.disabled or not item.fields:
            fields.append(item)
        elif item.required:
            # nella pagina una riga non dice quali colonne sono obbligatorie, e di solito lo sono tutte
            unknown = not any(column.required for column in item.fields)
            fields += [column.model_copy(update={
                "id": f"{item.id}-0-{column.id}",
                "label": f"{item.label}: {column.label}" if column.label else item.label,
                "required": column.required or unknown,
                "table": item.id,
            }) for column in item.fields]
        elif all(column.type == "file" for column in item.fields):  # solo allegati: li aggiunge l'utente
            fields.append(item)
        else:
            fields.append(item.model_copy(update={"fields": [
                column.model_copy(update={"id": f"{item.id}-0-{column.id}", "table": item.id}) for column in item.fields]}))
    return schema.model_copy(update={"fields": fields})


def _first_rows(schema: dict[str, Any]) -> dict[str, list[dict]]:
    """Le celle della prima riga di ogni tabella che l'agente può compilare."""
    rows: dict[str, list[dict]] = {}
    for item in schema.get("fields") or []:
        for cell in [item, *(item.get("fields") or [])]:
            if table := cell.get("table"):
                if cell is not item and cell.get("label"):  # fuori dalla tabella, l'etichetta deve dire anche quale
                    cell = {**cell, "label": f"{item.get('label')}: {cell['label']}"}
                rows.setdefault(table, []).append(cell)
    return rows


def _row(field_id: str, table: str) -> int | None:
    row = re.match(r"-(\d+)-", field_id[len(table):]) if field_id.startswith(table) else None
    return int(row.group(1)) if row else None


def with_rows(schema: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """Lo schema con le celle di tutte le righe che hanno almeno un valore, oltre a quelle della prima riga obbligatoria."""
    known = {item.get("id") for item in schema.get("fields") or []}
    more = []
    for table, cells in _first_rows(schema).items():
        written = {_row(field_id, table) for field_id, value in values.items() if not is_empty(value)} - {None}
        for row in sorted(written):
            for cell in cells:
                field_id = f"{table}-{row}-{cell['id'][len(table) + 3:]}"
                if field_id not in known:
                    more.append({**cell, "id": field_id, "initial_value": None,
                                 "label": f"{cell.get('label')} (riga {row + 1})" if row else cell.get("label")})
    return {**schema, "fields": [*schema["fields"], *more]} if more else schema


def form_with_rows(schema: FormSchema, values: dict[str, Any]) -> FormSchema:
    return FormSchema.model_validate(with_rows(schema.model_dump(exclude_unset=True), values))


def beyond_last_row(field: FormField) -> bool:
    return bool(field.table) and (_row(field.id, field.table) or 0) >= MAX_ROWS


def table_note(schema: dict[str, Any]) -> str:
    """Come si compila una tabella, solo nei moduli che ne hanno una: gli altri non cambiano di una parola."""
    if not _first_rows(schema):
        return ""
    return ("The fields with `table` in the schema are the cells of a table. They are normal fields: fill them with set_field "
            "like the others. Their id is `table-row-column`, and rows start from 0: the schema has the first row, `-0-`. "
            "When the user gives more than one entry for the same table, write one row "
            "for each: the same ids with `-1-`, `-2-` and so on, after the rows that already have values and without skipping "
            "numbers. If the user wants a second entry, such as another certificate, it is a new row of this same request: "
            "never say that the form takes only one or that they need another request, and do not call triage_handoff for "
            "it. A new row opens on the page by itself when you write in it. In every row you write, fill all the columns "
            "the user gave and ask for the missing ones. An optional table (inside a field of type array) stays empty unless "
            f"the user gives data for it: do not ask. You can write at most {MAX_ROWS} rows for each table: the user adds the "
            "others on the page, with the button «Aggiungi inserimento». You cannot remove a row: the user does it, with "
            "«Rimuovi inserimento» under the row.")


def removed_rows_note(schema: dict[str, Any], values: dict[str, Any], written: dict[str, Any]) -> str:
    """Dice al modello che una riga scritta da lui l'ha tolta l'utente: la ritrovava nella conversazione e la rimetteva.

    `written` sono i valori che l'agente ha scritto in questo modulo. Se nella pagina non ne resta nessuno, la pagina è
    stata ricaricata: non ha tolto niente nessuno.
    """
    written = {field_id: value for field_id, value in written.items() if not is_empty(value)}
    gone = {field_id for field_id in written if is_empty(values.get(field_id))}
    if gone == set(written):
        return ""
    tables = [table for table in _first_rows(schema) if any(_row(field_id, table) is not None for field_id in gone)]
    if not tables:
        return ""
    return (f"The user removed rows that you had written in these tables: {', '.join(tables)}. It was their choice, and uniTicket "
            "also empties the rows below the one they removed. Do not write those entries again on your own, even if they are "
            "in the conversation: only if the user asks for them now. If data of these tables are missing, say that the row is "
            "empty and ask the user what they want in it.")


def with_row_counts(schema: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """I valori con il numero di righe di ogni tabella aperta: senza, per uniTicket la tabella è vuota."""
    counts = {}
    for table in {item["table"] for item in schema.get("fields") or [] if item.get("table")}:
        rows = [row for field_id, value in values.items() if (row := _row(field_id, table)) is not None and not is_empty(value)]
        counts |= {f"{table}-TOTAL_FORMS": max(rows, default=0) + 1, f"{table}-INITIAL_FORMS": 0}
    return values | counts
