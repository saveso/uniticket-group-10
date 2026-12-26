import { readFields, type FormField } from "./schema";

const FORM = 'form[method="post"][enctype="multipart/form-data"]';
// /tickets/new/<struttura>/<tipologia>/, anche se uniTicket non sta alla radice del sito
const NEW_TICKET = /\/new\/([^/]+)\/([^/]+)\/?$/;

export interface OpenForm {
  category_id: number;
  module_id: number;
  name: string;
  structure_name: string;
  fields: FormField[];
}

export interface PageUser {
  first_name: string;
  last_name: string;
  email: string;
  /** La matricola; null se la pagina non la dice, per esempio per un esterno. */
  identifier: number | null;
  is_employee: boolean;
  taxpayer_id: string;
}

export const text = (el: Element | null | undefined) =>
  (el?.textContent ?? "").split(/\s+/).filter(Boolean).join(" ");

/**
 * Un numero per la tipologia, ricavato dal suo indirizzo (FNV-1a su 31 bit): la pagina non dice quello di uniTicket, e
 * all'agente serve solo che la stessa tipologia abbia sempre lo stesso numero.
 */
export function categoryId(structure: string, category = ""): number {
  let hash = 0x811c9dc5;
  for (const byte of new TextEncoder().encode(`${structure}/${category}`))
    hash = Math.imul(hash ^ byte, 0x01000193);
  return hash >>> 1 || 1;
}

/** La tipologia del modulo aperto nella pagina, se è la pagina di una nuova richiesta. */
export function openCategory(
  doc: Document = document,
): { id: number; form: HTMLFormElement } | null {
  const path = NEW_TICKET.exec(new URL(doc.URL).pathname);
  const form = doc.querySelector<HTMLFormElement>(FORM);
  if (!path || !form) return null;
  return { id: categoryId(decodeURIComponent(path[1]), decodeURIComponent(path[2])), form };
}

/** Il modulo aperto, con i valori che ha in questo momento. */
export function readOpenForm(doc: Document = document): OpenForm | null {
  const open = openCategory(doc);
  if (!open) return null;
  const title = doc.querySelector(".title-div");
  return {
    category_id: open.id,
    module_id: open.id,
    name: text(title?.querySelector("h2")),
    // sotto il titolo c'è "struttura - descrizione"
    structure_name: text(title?.querySelector("h5")).split(" - ", 1)[0],
    fields: readFields(open.form),
  };
}

/** Mette nella pagina originale i due segni con cui il widget trova il modulo (di solito li mette il nostro Django). */
export function markForm(doc: Document = document): void {
  const open = openCategory(doc);
  if (!open || doc.getElementById("assistant-page-content")) return;
  let host = open.form.parentElement!;
  if (host.id) {
    host = doc.createElement("div");
    open.form.replaceWith(host);
    host.append(open.form);
  }
  host.id = "assistant-page-content";
  const marker = doc.createElement("span");
  marker.hidden = true;
  marker.dataset.assistantModule = "";
  marker.dataset.categoryId = String(open.id);
  host.prepend(marker);
}

/** Il link per scegliere una nuova richiesta: da lì parte la lettura del catalogo. */
export const newTicketUrl = (doc: Document = document): string | null =>
  doc.querySelector<HTMLAnchorElement>('nav a[href$="/new/"]')?.href ?? null;

/** Il link alla pagina dell'utente: c'è solo dopo l'accesso. */
export const accountUrl = (doc: Document = document): string | null =>
  doc.querySelector<HTMLAnchorElement>('nav a[href$="/account/"]')?.href ?? null;

/**
 * I dati dell'utente dalla sua pagina, gli stessi che il nostro Django manda all'agente (assistant/context.py). Il nome della
 * riga della matricola lo sceglie chi configura uniTicket; se ce ne sono due, vale quella da dipendente.
 */
export function readUser(doc: Document): PageUser {
  const rows = new Map(
    Array.from(doc.querySelectorAll("tr"), (row) => [
      text(row.querySelector("th")).toLowerCase(),
      text(row.querySelector("td")),
    ]),
  );
  const value = (...names: string[]) => {
    const found = names.map((name) => rows.get(name)).find(Boolean) ?? "";
    return found === "-" ? "" : found;
  };
  const identifiers = Array.from(rows)
    .filter(([name, id]) => /matricola|identificativo|dipendent|utente|student/.test(name) && /^0*[1-9]\d*$/.test(id))
    .map(([name, id]) => ({ identifier: Number(id), is_employee: name.includes("dipendent") }));
  const { identifier, is_employee } = identifiers.find((item) => item.is_employee) ??
    identifiers[0] ?? { identifier: null, is_employee: false };
  return {
    identifier,
    is_employee,
    taxpayer_id: value("codice fiscale", "taxpayer id"),
    first_name: value("nome", "name", "first name"),
    last_name: value("cognome", "surname", "last name"),
    email: value("e-mail", "email"),
  };
}
