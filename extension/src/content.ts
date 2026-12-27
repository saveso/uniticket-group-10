import { agentFetch } from "./agent";
import { CATALOG_LIFE, readCatalog, type Category, type SavedCatalog } from "./catalog";
import { fileOf, toBase64, type SavedFile } from "./file";
import type { Memories } from "./memory";
import { accountUrl, markForm, newTicketUrl, readOpenForm, readUser, type PageUser } from "./page";
import { createBackend, ownerOf, type SavedThread } from "./server";
import { readTickets } from "./tickets";
import { mountAssistantWidget } from "./widget";

const THREAD = "thread";
const CATALOG = "catalog";
const FILE = "file";
const MEMORIES = "memories";
const MEMORY_NOTE = {
  it: "I dati si salvano solo in questo browser: su un altro computer non li trovi, e su uno condiviso è meglio non accendere la memoria.",
  en: "Your data are saved only in this browser: you will not find them on another computer, and on a shared one it is better to keep memory off.",
};
/** In questa scheda la chat era aperta: uniTicket ricarica la pagina a ogni passaggio, e la chiuderebbe. */
const OPEN = "assistente-uniticket-aperto";

const parse = (html: string) => new DOMParser().parseFromString(html, "text/html");
const get: typeof fetch = (input, init) =>
  fetch(input, { ...init, credentials: "same-origin" });

async function load<T>(key: string): Promise<T | null> {
  return ((await chrome.storage.local.get(key))[key] as T | undefined) ?? null;
}

/** Fa una cosa una volta sola per pagina; se non riesce, o il risultato non è `good`, la volta dopo riprova. */
function once<T>(work: () => Promise<T>, good: (value: T) => boolean = () => true): () => Promise<T> {
  let result: Promise<T> | null = null;
  return () => {
    result ??= work().then(
      (value) => {
        if (!good(value)) result = null;
        return value;
      },
      (error: unknown) => {
        result = null;
        throw error;
      },
    );
    return result;
  };
}

function start(account: string) {
  const user = once<PageUser>(
    async () => {
      const response = await get(account);
      if (!response.ok) throw new Error(`Pagina dell'utente non disponibile: ${response.status}`);
      return readUser(parse(await response.text()));
    },
    (found) => ownerOf(found) !== null,
  );

  const catalog = once<Category[]>(async () => {
    const owner = ownerOf(await user());
    const saved = await load<SavedCatalog>(CATALOG);
    if (saved?.owner === owner && Date.now() - saved.readAt < CATALOG_LIFE) return saved.categories;
    const newTicket = newTicketUrl();
    if (!newTicket) throw new Error("Manca il link per una nuova richiesta");
    const { categories, complete } = await readCatalog(newTicket, get, parse);
    if (!categories.length) throw new Error("Il catalogo è vuoto");
    if (complete && owner !== null) {
      const fresh: SavedCatalog = { owner, readAt: Date.now(), categories };
      await chrome.storage.local.set({ [CATALOG]: fresh });
    }
    return categories;
  });

  const request = createBackend({
    agent: agentFetch,
    form: () => readOpenForm(),
    catalog: () => catalog().catch(() => null),
    user,
    tickets: (question) => readTickets(new URL("..", account).href, question, get, parse),
    loadThread: () => load<SavedThread>(THREAD),
    saveThread: (thread) => chrome.storage.local.set({ [THREAD]: thread }),
    memories: {
      load: () => load<Memories>(MEMORIES),
      save: (memories) => chrome.storage.local.set({ [MEMORIES]: memories }),
    },
  });

  const sentFile = {
    load: async () => {
      const saved = (await chrome.storage.session.get(FILE))[FILE] as SavedFile | undefined;
      if (!saved) return null;
      const thread = await load<SavedThread>(THREAD);
      const file = fileOf(saved, ownerOf(await user()), thread?.id);
      if (!file) await chrome.storage.session.remove(FILE);
      return file;
    },
    save: async (file: File) => {
      // prima si toglie quello di prima: se questo non ci sta (oltre i 7 MB circa) non deve restare l'altro
      await chrome.storage.session.remove(FILE);
      const thread = await load<SavedThread>(THREAD);
      // se non si riconosce chi è, la conversazione salvata può essere di un altro
      if (!thread || thread.owner !== ownerOf(await user())) return;
      const { name, type } = file;
      const saved: SavedFile = {
        owner: thread.owner,
        thread: thread.id,
        name,
        type,
        content: await toBase64(file),
      };
      await chrome.storage.session.set({ [FILE]: saved });
    },
  };

  markForm();
  const root = document.createElement("div");
  root.id = "assistant-widget";
  root.className = "assistant-widget";
  document.body.append(root);
  const language = document.documentElement.lang || "it";
  mountAssistantWidget(root, {
    request,
    language,
    sentFile,
    memoryNote: language.startsWith("en") ? MEMORY_NOTE.en : MEMORY_NOTE.it,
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
