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

/** Li scrive uniTicket in ogni modulo e l'agente li conosce dallo schema: si mandano solo se l'utente li cambia. */
const WRITTEN_BY_UNITICKET = ["ticket_subject", "ticket_description"];

/**
 * I valori del modulo come sono adesso nella pagina. Quelli ricordati non bastano: il calendario di uniTicket scrive la
 * data senza avvisare, una richiesta copiata da un'altra arriva già compilata, e togliendo una riga di una tabella
 * uniTicket ricrea quelle sotto, vuote e con un altro numero.
 */
export function currentValues(
  fields: Record<string, unknown>,
  root: ParentNode | null,
): Record<string, unknown> {
  if (!root) return fields;
  const tables = [...rowCounters(root).keys()];
  const current = Object.fromEntries(
    Object.entries(fields).filter(([name]) => !cellOf(name, tables)),
  );
  for (const el of root.querySelectorAll<Control>("input, textarea, select")) {
    // solo i campi del modulo, che Django chiama id_…: uniTicket ne aggiunge altri, come il pulsante di conferma
    if (!el.name || !el.id.startsWith("id_") || el.type === "hidden") continue;
    if (el instanceof HTMLInputElement && el.type === "radio" && !el.checked) continue;
    const value = readFieldValue(el, root);
    const unsaid =
      value === "" ||
      value === false ||
      (Array.isArray(value) && !value.length) ||
      WRITTEN_BY_UNITICKET.includes(el.name);
    if (!unsaid || el.name in current) current[el.name] = value;
  }
  return current;
}
