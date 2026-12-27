/** Un campo del modulo come lo vuole l'agente (agent/app/client/api.py). */
export interface FormField {
  id: string;
  label: string;
  type: string;
  required: boolean;
  constraints: Record<string, unknown>;
  initial_value: unknown;
  disabled?: true;
  fields?: FormField[];
}

type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

// Regole di uniTicket che la pagina non dichiara: i formati accettati (DATE_INPUT_FORMATS e DATETIME_INPUT_FORMATS) e i
// numeri, che non possono essere negativi.
const LOWEST_NUMBER = 0;
const DATE_FORMATS = ["%d/%m/%Y", "%Y-%m-%d"];
const DATETIME_FORMATS = ["%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M"];
const ROWS = "-TOTAL_FORMS";
const TABLE_INFO = /-(TOTAL|INITIAL|MIN_NUM|MAX_NUM)_FORMS$/;

const tag = (el: Element) => el.tagName.toLowerCase();
const inputType = (el: Control) => (tag(el) === "input" ? (el as HTMLInputElement).type : tag(el));
const plain = (text: string | null | undefined) =>
  (text ?? "").split(/\s+/).filter(Boolean).join(" ");
const labelText = (label: Element | null) => plain(label?.textContent).replace(/\s*:$/, "");

/**
 * L'etichetta di un campo e il contenitore più piccolo che la comprende. Un gruppo di caselle o di pulsanti non ha un id
 * suo (`id` vuoto): la sua etichetta è quella che non è legata a nessun controllo.
 */
function labelled(
  control: Element,
  id: string,
  form: Element,
): { label: Element | null; block: Element | null } {
  for (let block = control.parentElement; block; block = block.parentElement) {
    const label = Array.from(block.querySelectorAll("label")).find((item) =>
      id ? item.htmlFor === id : !item.htmlFor && !item.querySelector("input, select, textarea"),
    );
    if (label) return { label, block };
    if (block === form) break;
  }
  return { label: null, block: null };
}

/** L'asterisco accanto all'etichetta: scelte multiple e tabelle obbligatorie non hanno l'attributo required. */
const starred = (block: Element | null) =>
  Array.from(block?.childNodes ?? []).some(
    (node) => node.nodeType === 3 && node.textContent?.includes("*"),
  );

function numberLimit(value: string): number | undefined {
  return value !== "" && Number.isFinite(Number(value)) ? Number(value) : undefined;
}

function typeOf(control: Control, group: boolean): string {
  const type = inputType(control);
  if (type === "checkbox") return group ? "multiple_choice" : "boolean";
  if (type === "radio") return "choice";
  if (type === "select")
    return (control as HTMLSelectElement).multiple ? "multiple_choice" : "choice";
  if (type === "number") return (control as HTMLInputElement).step === "1" ? "integer" : "number";
  if (type === "datetime-local" || control.classList.contains("uniticket-datetimepicker"))
    return "datetime";
  if (["date", "time", "email", "url", "file", "hidden", "password"].includes(type)) return type;
  return "text";
}

/** Le opzioni, con il testo che l'utente legge. Alcuni moduli ripetono la stessa opzione: ne basta una. */
function choicesOf(controls: Control[]): { value: string; label: string }[] {
  const [first] = controls;
  const choices =
    tag(first) === "select"
      ? Array.from((first as HTMLSelectElement).options, (option) => ({
          value: option.value,
          label: plain(option.textContent),
        }))
      : controls.map((control) => ({
          value: control.value,
          label: labelText((control as HTMLInputElement).labels?.[0] ?? null) || control.value,
        }));
  return choices.filter(
    (choice, i) => choices.findIndex((item) => item.value === choice.value) === i,
  );
}

/** Il valore che il campo ha adesso nella pagina; null se è vuoto. */
function valueOf(controls: Control[], type: string): unknown {
  const [first] = controls;
  if (type === "file") return null;
  if (type === "boolean") return (first as HTMLInputElement).checked || null;
  if (tag(first) === "select" && (first as HTMLSelectElement).multiple) {
    const chosen = Array.from(
      (first as HTMLSelectElement).selectedOptions,
      (option) => option.value,
    );
    return chosen.length ? chosen : null;
  }
  if (["checkbox", "radio"].includes(inputType(first))) {
    const chosen = controls
      .filter((item) => (item as HTMLInputElement).checked)
      .map((item) => item.value);
    return type === "choice" ? (chosen[0] ?? null) : chosen.length ? chosen : null;
  }
  return first.value || null;
}

function readField(id: string, controls: Control[], form: Element): FormField {
  const [first] = controls;
  // Django numera le caselle e i pulsanti di un gruppo, anche se è uno solo, e li mette in un elemento con l'id del campo
  const group = first.id === `id_${id}_0`;
  const type = typeOf(first, group);
  // un campo nascosto non ha etichetta: cercandola si prenderebbe quella di un altro
  const { label, block } =
    type === "hidden" ? { label: null, block: null } : labelled(first, group ? "" : first.id, form);
  const constraints: Record<string, unknown> = {};
  const { maxLength, minLength } = first as HTMLInputElement;
  if (maxLength > 0) constraints.max_length = maxLength;
  if (minLength > 0) constraints.min_length = minLength;
  if (type === "integer" || type === "number") {
    const min = numberLimit((first as HTMLInputElement).min);
    const max = numberLimit((first as HTMLInputElement).max);
    constraints.min_value = min ?? LOWEST_NUMBER;
    if (max !== undefined) constraints.max_value = max;
  }
  if (type === "choice" || type === "multiple_choice") constraints.choices = choicesOf(controls);
  if (type === "date") constraints.input_formats = DATE_FORMATS;
  if (type === "datetime") constraints.input_formats = DATETIME_FORMATS;
  return {
    id,
    label: labelText(label) || plain(id.replaceAll("_", " ")),
    type,
    required: type !== "hidden" && (first.required || starred(block)),
    constraints,
    initial_value: valueOf(controls, type),
    ...(controls.every((control) => control.disabled) ? { disabled: true as const } : {}),
  };
}

function groupByName(controls: Control[]): Map<string, Control[]> {
  const groups = new Map<string, Control[]>();
  for (const control of controls)
    groups.set(control.name, [...(groups.get(control.name) ?? []), control]);
  return groups;
}

/**
 * Le colonne di una tabella, con i valori della prima riga: l'agente compila quella (agent/app/forms/tables.py). Senza
 * righe, le colonne si leggono dal modello nascosto con cui uniTicket ne aggiunge.
 */
function readTable(id: string, total: Control, cells: Control[], form: Element): FormField {
  const { label, block } = labelled(total, `id_${id}`, form);
  const rows = cells.map((cell) => cell.name.slice(id.length + 1).split("-", 1)[0]);
  const row = rows.includes("0") ? "0" : rows[0];
  const prefix = `${id}-${row}-`;
  const columns = groupByName(cells.filter((cell) => cell.name.startsWith(prefix)));
  return {
    id,
    label: labelText(label) || plain(id.replaceAll("_", " ")),
    type: "array",
    required: starred(block),
    constraints: {},
    initial_value: null,
    fields: Array.from(columns, ([name, controls]) => {
      const column = readField(name, controls, form);
      return { ...column, id: name.slice(prefix.length) };
    }),
  };
}

/**
 * I campi di un modulo di uniTicket, letti dalla pagina.
 *
 * Django dà ai campi del modulo un id che comincia con `id_`: così restano fuori il token CSRF e i pulsanti di invio,
 * che stanno nello stesso form.
 */
export function readFields(form: Element): FormField[] {
  const controls = Array.from(form.querySelectorAll<Control>("input, select, textarea")).filter(
    (control) =>
      control.name &&
      control.id.startsWith("id_") &&
      !/captcha/i.test(control.name) &&
      !["submit", "button", "reset", "image"].includes(inputType(control)),
  );
  const tables = controls
    .filter((control) => control.name.endsWith(ROWS))
    .map((control) => control.name.slice(0, -ROWS.length));
  const tableOf = (name: string) => tables.find((id) => name.startsWith(`${id}-`));

  const fields: FormField[] = [];
  const done = new Set<string>();
  for (const [name, group] of groupByName(controls)) {
    const table = tableOf(name);
    if (!table) fields.push(readField(name, group, form));
    else if (!done.has(table)) {
      done.add(table);
      const own = controls.filter((control) => control.name.startsWith(`${table}-`));
      const total = own.find((control) => control.name === `${table}${ROWS}`)!;
      fields.push(
        readTable(
          table,
          total,
          own.filter((control) => !TABLE_INFO.test(control.name)),
          form,
        ),
      );
    }
  }
  return fields;
}
