import { text } from "./page";

/**
 * Le richieste già inviate, lette dalle pagine che l'utente può aprire, con la forma che dà il nostro Django
 * (uniticket/extensions/assistant/tickets.py). Solo pagine che non cambiano niente: quella dei messaggi segna come lette
 * le risposte dell'ufficio, quindi si apre solo se non ce ne sono di nuove. L'API di uniTicket non si usa: il dettaglio
 * va in errore se ci sono messaggi, e /api/ticket/close/ chiude la richiesta anche solo leggendola.
 */
export interface TicketQuestion {
  /** Il codice di una richiesta; senza, l'elenco. */
  code?: string | null;
  open_only?: boolean;
}

const MAX_TICKETS = 20;
const MAX_MESSAGES = 20;
const MAX_TEXT = 2000;
const CODE = /^[\w-]+$/;
const NOT_FOUND = { error: "L'utente non ha una richiesta con questo codice.", status: 404 };

const cut = (value: string) =>
  value.length <= MAX_TEXT ? value : `${value.slice(0, MAX_TEXT)} […]`;

/** Lo stato e l'esito dai bollini colorati: il primo dice lo stato, il colore non cambia con la lingua. */
function status(root: Element | null | undefined) {
  const [first, outcome] = root?.querySelectorAll(".badge") ?? [];
  if (first?.matches(".bg-success")) {
    const closing_status = text(outcome ?? root?.querySelector("svg title"));
    return { status: "chiuso", ...(closing_status && { closing_status }) };
  }
  if (first?.matches(".bg-warning")) return { status: "in lavorazione" };
  if (first?.matches(".bg-danger")) return { status: "in attesa di presa in carico" };
  return { status: text(first) || "non disponibile" };
}

/** Un testo scritto dall'ufficio o dall'utente, con gli a capo e gli indirizzi dei link. */
function written(nodes: Element[]): string {
  const lines = nodes.flatMap((node) => {
    const copy = node.cloneNode(true) as Element;
    for (const link of copy.querySelectorAll("a[href]")) {
      const href = link.getAttribute("href")!;
      if (text(link) !== href) link.append(` (${href})`);
    }
    for (const end of copy.querySelectorAll("br, p, li, div")) end.append("\n");
    for (const br of copy.querySelectorAll("br")) br.replaceWith("\n");
    return (copy.textContent ?? "").split("\n");
  });
  return cut(lines.map((line) => line.split(/\s+/).filter(Boolean).join(" ")).filter(Boolean).join("\n"));
}

/** Quanti messaggi ha ogni richiesta non chiusa, e quanti dell'ufficio sono da leggere. */
function messageCounts(doc: Document): Map<string, { messages: number; unread_from_office: number }> {
  const counts = new Map();
  for (const row of doc.querySelectorAll("tbody tr")) {
    const code = row.querySelector("a[href]")?.getAttribute("href")?.split("/").filter(Boolean).at(-1);
    const cell = row.querySelectorAll("td")[3];
    if (code && cell)
      counts.set(code, {
        messages: parseInt(text(cell)) || 0,
        unread_from_office: parseInt(text(cell.querySelector(".badge"))) || 0,
      });
  }
  return counts;
}

async function list(root: string, openOnly: boolean, get: typeof fetch, parse: Parse) {
  // la stessa chiamata con cui la Dashboard riempie la sua tabella, dalla richiesta più recente
  const args = {
    draw: 1,
    start: 0,
    length: MAX_TICKETS,
    search: { value: "" },
    order: [{ column: 4, dir: "desc" }],
  };
  const [table, messages] = await Promise.all([
    get(`${root}user_all_tickets.json`, {
      method: "POST",
      body: new URLSearchParams({ args: JSON.stringify(args) }),
    }),
    get(`${root}messages/`),
  ]);
  if (!table.ok) throw new Error(`Elenco delle richieste non disponibile: ${table.status}`);
  const { recordsTotal, data } = (await table.json()) as { recordsTotal: number; data: string[][] };
  const counts = messageCounts(parse(messages.ok ? await messages.text() : ""));
  const tickets = data.map((row) => ({
    code: row[2],
    subject: row[1],
    category: row[3],
    created: row[4],
    ...status(parse(row.at(-1)!).body),
    ...counts.get(row[2]),
    url: new URL(`${root}tickets/${row[2]}/`).pathname,
  }));
  return {
    count: recordsTotal,
    tickets: openOnly ? tickets.filter((ticket) => ticket.status !== "chiuso") : tickets,
    note:
      "Qui non ci sono il testo delle risposte dell'ufficio e il motivo di una chiusura: prima di parlarne leggili con " +
      "get_my_ticket.",
  };
}

/** Le righe della tabella di una richiesta. La prima con un'etichetta è quella di uniTicket, le altre sono del modulo. */
function rows(doc: Document): Map<string, HTMLTableCellElement> {
  const found = new Map<string, HTMLTableCellElement>();
  for (const row of doc.querySelectorAll(".ticket_detail tr")) {
    const [label, cell] = [text(row.querySelector("th")), row.querySelector("td")];
    if (label && cell && !found.has(label)) found.set(label, cell);
  }
  return found;
}

function readMessages(doc: Document) {
  const cards = Array.from(doc.querySelectorAll("article")).filter((card) => card.querySelector(".category"));
  return {
    messages_count: cards.length,
    messages: cards.slice(-MAX_MESSAGES).map((card) => {
      const title = card.querySelector(".it-card-title");
      const body: Element[] = [];
      // il testo sta dopo il titolo; dopo il testo ci sono l'allegato e il pulsante per eliminare il messaggio
      for (let el = title?.nextElementSibling; el; el = el.nextElementSibling) {
        if (el.matches("button, .modal") || el.querySelector('a[href*="/download/"]')) break;
        body.push(el);
      }
      return {
        // il nome di chi ha scritto non serve: tra parentesi c'è l'ufficio, o "Utente"
        from: /\((Utente|User)\)$/.test(text(card.querySelector(".category"))) ? "utente" : "ufficio",
        subject: text(title),
        text: written(body),
        date: text(card.querySelector(".data")),
      };
    }),
  };
}

async function detail(root: string, code: string, get: typeof fetch, parse: Parse) {
  if (!CODE.test(code)) return NOT_FOUND;
  const page = `${root}tickets/${code}/`;
  const response = await get(page);
  if (response.status === 404) return NOT_FOUND;
  const doc = parse(await response.text());
  const cells = rows(doc);
  if (!response.ok || !cells.size) throw new Error(`Richiesta non disponibile: ${response.status}`);
  const field = (label: string) => text(cells.get(label));
  const paragraphs = (label: string) => (cells.has(label) ? written([cells.get(label)!]) : "");
  const url = new URL(page).pathname;
  const ticket = {
    code,
    subject: field("Oggetto"),
    category: field("Tipo di richiesta"),
    // nella stessa cella ci sono nome, email e codice fiscale dell'utente: si prende solo la data
    created: text(cells.get("Creato da")).match(/ - (.*?\d{1,2}:\d{2})/)?.[1] ?? "",
    ...status(cells.get("Stato")),
    ...(cells.has("Data chiusura") && {
      closed: field("Data chiusura"),
      closing_reason: paragraphs("Motivazione chiusura"),
    }),
    description: paragraphs("Descrizione"),
    offices: Array.from(cells.get("Competenza")?.querySelectorAll("li > b") ?? [], text),
    url,
  };
  const link = doc.querySelector(`a[href$="/tickets/${code}/messages/"]`);
  if (!link) return { ...ticket, messages_count: 0, messages: [] };
  if (link.querySelector(".badge"))
    return {
      ...ticket,
      messages_url: `${url}messages/`,
      note:
        "Ci sono risposte dell'ufficio che l'utente non ha ancora letto. Da qui non si aprono, perché uniTicket le " +
        "segnerebbe come lette: di' all'utente che c'è una risposta nuova e dagli il link messages_url.",
    };
  const messages = await get(`${page}messages/`);
  if (!messages.ok) throw new Error(`Messaggi non disponibili: ${messages.status}`);
  return { ...ticket, ...readMessages(parse(await messages.text())) };
}

type Parse = (html: string) => Document;

/** `root` è l'indirizzo di uniTicket, con la barra finale. */
export const readTickets = (
  root: string,
  { code, open_only = false }: TicketQuestion,
  get: typeof fetch,
  parse: Parse,
): Promise<object> => (code ? detail(root, code, get, parse) : list(root, open_only, get, parse));
