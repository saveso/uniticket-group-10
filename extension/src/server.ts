import type { AgentFetch } from "./agent";
import type { Category } from "./catalog";
import { MAX_FILE, toBase64 } from "./file";
import { createMemory, type MemoryStorage } from "./memory";
import type { OpenForm, PageUser } from "./page";
import { takeQuestions } from "./questions";
import type { TicketQuestion } from "./tickets";

/** L'ultima conversazione, e di chi è: sullo stesso browser può entrare un'altra persona. */
export interface SavedThread {
  id: string;
  owner: string;
  usedAt: number;
}

export interface Backend {
  agent: AgentFetch;
  form: () => OpenForm | null;
  /** Le richieste che l'utente può aprire; null se non si riescono a leggere. */
  catalog: () => Promise<Category[] | null>;
  user: () => Promise<PageUser>;
  /** Le richieste già inviate: si leggono solo quando l'agente le chiede. */
  tickets: (question: TicketQuestion) => Promise<object>;
  loadThread: () => Promise<SavedThread | null>;
  saveThread: (thread: SavedThread) => Promise<void>;
  memories: MemoryStorage;
  now?: () => number;
}

/**
 * Di chi sono i dati tenuti nel browser; null se la pagina dell'utente non dice chi è, per esempio perché al suo posto è
 * arrivata quella di accesso. Senza un proprietario non si salva e non si rilegge niente: potrebbe essere di un altro.
 */
export const ownerOf = ({ first_name, last_name, email }: PageUser): string | null =>
  first_name || last_name || email ? [first_name, last_name, email].join("|") : null;

// come CONVERSATION_DAYS dell'agente, che dopo 30 giorni senza uso cancella la conversazione
export const THREAD_LIFE = 30 * 24 * 60 * 60 * 1000;
const MESSAGES = /^\/api\/assistant\/thread\/([0-9a-f-]{36})\/messages\/$/;
const MEMORY = "/api/assistant/memory/";

const NO_TICKETS =
  "Le richieste dell'utente non si riescono a leggere ora: può vederle nella Dashboard di uniTicket.";

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

/** Fa leggere un documento all'agente. Lo stato vero è nella risposta, che parte prima che il file sia stato letto. */
async function readDocument(agent: AgentFetch, file: File): Promise<Response> {
  if (file.size > MAX_FILE)
    return json({ detail: "Il file è troppo grande: al massimo 10 MB." }, 413);
  const body = JSON.stringify({ name: file.name, content: await toBase64(file) });
  const response = await agent({ path: "/extension/document", method: "POST", body });
  if (!response.ok) return response;
  const { status, ...answer } = await response.json();
  return json(answer, status);
}

/**
 * Risponde al widget al posto del nostro Django, che nell'uniTicket originale non c'è: tiene il numero della
 * conversazione nel browser e aggiunge a ogni messaggio il modulo aperto e i dati dell'utente.
 */
export function createBackend({
  agent,
  form,
  catalog,
  user,
  tickets,
  loadThread,
  saveThread,
  memories,
  now = Date.now,
}: Backend): typeof fetch {
  const owner = async () => ownerOf(await user());
  const use = async (id: string) => {
    const mine = await owner();
    if (mine !== null) await saveThread({ id, owner: mine, usedAt: now() });
  };
  const memory = createMemory(memories, owner, now);

  return async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : String(input), location.href);
    const path = url.pathname;

    if (path === "/api/assistant/thread/current/") {
      const saved = await loadThread();
      const mine = saved && saved.owner === (await owner()) && now() - saved.usedAt < THREAD_LIFE;
      return json({ thread_id: mine ? saved.id : null });
    }
    if (path === "/api/assistant/thread/new/") {
      const id = crypto.randomUUID();
      await use(id);
      return json({ thread_id: id });
    }
    const messages = MESSAGES.exec(path);
    if (messages)
      return agent(
        { path: `/extension/conversation/${messages[1]}/messages`, method: "GET" },
        init?.signal,
      );
    if (path === "/api/assistant") {
      const body = JSON.parse(String(init?.body ?? "{}"));
      await use(body.threadId);
      const extra = {
        user: { ...(await user()), memory: await memory.context() },
        // shortcut: il catalogo (50 KB) parte con ogni messaggio; con un agente lontano, mandarlo solo se non lo ha già
        catalog: await catalog(),
        form_schema: form(),
      };
      const response = await agent(
        {
          path: "/extension/conversation",
          method: "POST",
          body: JSON.stringify({ ...body, ...extra }),
        },
        init?.signal,
      );
      if (!response.ok || !response.body) return response;
      const answered = takeQuestions(async ({ id, ...question }) => {
        const answer = await tickets(question).catch(() => ({ error: NO_TICKETS, status: 503 }));
        const path = `/extension/answer/${id}`;
        await agent({ path, method: "POST", body: JSON.stringify(answer) }).catch(() => {});
      });
      return new Response(response.body.pipeThrough(answered), response);
    }
    if (path === "/api/assistant/document/")
      return readDocument(agent, (init?.body as FormData).get("file") as File);
    if (path.startsWith(MEMORY)) {
      const body = String(init?.body ?? "");
      const answer = await memory.answer(path.slice(MEMORY.length), init?.method ?? "GET", body);
      return json(answer.body, answer.status);
    }
    return json({ detail: "Nell'estensione questa funzione non c'è." }, 501);
  };
}
