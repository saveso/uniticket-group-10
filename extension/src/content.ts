import { agentFetch } from "./agent";
import { CATALOG_LIFE, readCatalog, type Category, type SavedCatalog } from "./catalog";
import { accountUrl, markForm, newTicketUrl, readOpenForm, readUser, type PageUser } from "./page";
import { createBackend, ownerOf, type SavedThread } from "./server";
import { mountAssistantWidget } from "./widget";

const THREAD = "thread";
const CATALOG = "catalog";
/** In questa scheda la chat era aperta: uniTicket ricarica la pagina a ogni passaggio, e la chiuderebbe. */
const OPEN = "assistente-uniticket-aperto";

const parse = (html: string) => new DOMParser().parseFromString(html, "text/html");
const get: typeof fetch = (input) => fetch(input, { credentials: "same-origin" });

async function load<T>(key: string): Promise<T | null> {
  return ((await chrome.storage.local.get(key))[key] as T | undefined) ?? null;
}

/** Fa una cosa una volta sola per pagina; se non riesce, la volta dopo riprova. */
function once<T>(work: () => Promise<T>): () => Promise<T> {
  let result: Promise<T> | null = null;
  return () => {
    result ??= work().catch((error: unknown) => {
      result = null;
      throw error;
    });
    return result;
  };
}

function start(account: string) {
  const user = once<PageUser>(async () => {
    const response = await get(account);
    if (!response.ok) throw new Error(`Pagina dell'utente non disponibile: ${response.status}`);
    return readUser(parse(await response.text()));
  });

  const catalog = once<Category[]>(async () => {
    const owner = ownerOf(await user());
    const saved = await load<SavedCatalog>(CATALOG);
    if (saved?.owner === owner && Date.now() - saved.readAt < CATALOG_LIFE) return saved.categories;
    const newTicket = newTicketUrl();
    if (!newTicket) throw new Error("Manca il link per una nuova richiesta");
    const { categories, complete } = await readCatalog(newTicket, get, parse);
    if (!categories.length) throw new Error("Il catalogo è vuoto");
    const fresh: SavedCatalog = { owner, readAt: Date.now(), categories };
    if (complete) await chrome.storage.local.set({ [CATALOG]: fresh });
    return categories;
  });

  const request = createBackend({
    agent: agentFetch,
    form: () => readOpenForm(),
    catalog: () => catalog().catch(() => null),
    user,
    loadThread: () => load<SavedThread>(THREAD),
    saveThread: (thread) => chrome.storage.local.set({ [THREAD]: thread }),
  });

  markForm();
  const root = document.createElement("div");
  root.id = "assistant-widget";
  root.className = "assistant-widget";
  document.body.append(root);
  mountAssistantWidget(root, {
    request,
    language: document.documentElement.lang || "it",
    // qui non c'è ancora chi legge i documenti e ricorda i dati (server.ts risponde 501)
    documents: false,
    memory: false,
    open: sessionStorage.getItem(OPEN) === "1",
    onOpenChange: (open) => {
      sessionStorage.setItem(OPEN, open ? "1" : "0");
      // si legge appena l'utente apre la chat, così al primo messaggio di solito c'è già
      if (open) catalog().catch(() => {});
    },
  });
}

// Senza accesso non c'è niente da compilare; se c'è già il widget è il nostro uniTicket, e non ne servono due.
const account = accountUrl();
if (account && !document.getElementById("assistant-widget")) start(account);
