import { readFieldValue } from "./use-ticket-form";

type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

const ROWS = "-TOTAL_FORMS";
/** Come in agent/app/forms/tables.py. */
export const MAX_ROWS = 10;

/** Le tabelle della pagina: per ognuna, il campo nascosto in cui uniTicket conta le righe. */
function rowCounters(root: ParentNode): Map<string, HTMLInputElement> {
  const counters = Array.from(root.querySelectorAll<HTMLInputElement>("input")).filter((el) =>
    el.name?.endsWith(ROWS),
  );
  return new Map(counters.map((el) => [el.name.slice(0, -ROWS.length), el]));
}

/** La tabella e la riga di un campo che si chiama «tabella-riga-colonna»; null se non è una cella. */
function cellOf(name: string, tables: Iterable<string>): { table: string; row: number } | null {
  for (const table of tables) {
    const row = name.startsWith(`${table}-`) && /^\d+(?=-)/.exec(name.slice(table.length + 1));
    if (row) return { table, row: Number(row[0]) };
  }
  return null;
}

/**
 * Apre nella pagina la riga di una cella, se non c'è ancora, con il pulsante «Aggiungi inserimento» di uniTicket.
 *
 * Quel pulsante sta nel modulo e non dice di che tipo è: se lo script della pagina non ci fosse, premerlo invierebbe la
 * richiesta. Per questo il suo effetto normale si blocca sempre.
 */
export function openRow(fieldId: string, root: ParentNode): boolean {
  const counters = rowCounters(root);
  const cell = cellOf(fieldId, counters.keys());
  if (!cell || cell.row >= MAX_ROWS) return false;
  const counter = counters.get(cell.table)!;
  const button = Array.from(root.querySelectorAll<HTMLButtonElement>("button")).find(
    (el) => el.id === `add-form-${cell.table}`,
  );
  while (Number(counter.value) <= cell.row) {
    if (!button) return false;
    const before = counter.value;
    button.addEventListener("click", (event) => event.preventDefault(), { once: true });
    button.click();
    if (counter.value === before) return false;
  }
  return true;
}

/**
 * I valori del modulo con le righe che le tabelle hanno adesso nella pagina. Togliendo una riga uniTicket ricrea quelle
 * sotto, vuote e con un altro numero, senza avvisare: i valori ricordati non valgono più.
 */
export function withCurrentRows(
  fields: Record<string, unknown>,
  root: ParentNode | null,
): Record<string, unknown> {
  const tables = root ? [...rowCounters(root).keys()] : [];
  if (!root || !tables.length) return fields;
  const current = Object.fromEntries(
    Object.entries(fields).filter(([name]) => !cellOf(name, tables)),
  );
  for (const el of root.querySelectorAll<Control>("input, textarea, select")) {
    if (!el.name || !cellOf(el.name, tables)) continue;
    if (el instanceof HTMLInputElement && el.type === "radio" && !el.checked) continue;
    const value = readFieldValue(el, root);
    if (value !== "" && value !== false && !(Array.isArray(value) && !value.length))
      current[el.name] = value;
  }
  return current;
}
