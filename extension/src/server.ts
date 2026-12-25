import type { AgentFetch } from "./agent";
import type { OpenForm, PageUser } from "./page";

/** L'ultima conversazione, e di chi è: sullo stesso browser può entrare un'altra persona. */
export interface SavedThread {
  id: string;
  owner: string;
  usedAt: number;
}

export interface Backend {
  agent: AgentFetch;
  form: () => OpenForm | null;
  user: () => Promise<PageUser>;
  loadThread: () => Promise<SavedThread | null>;
  saveThread: (thread: SavedThread) => Promise<void>;
  now?: () => number;
}

export const THREAD_LIFE = 12 * 60 * 60 * 1000;
const MESSAGES = /^\/api\/assistant\/thread\/([0-9a-f-]{36})\/messages\/$/;
// spenta e già chiesta: l'agente non propone di ricordare i dati, che qui non si possono ancora salvare
const NO_MEMORY = { enabled: false, asked: true, values: {} };

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

/**
 * Risponde al widget al posto del nostro Django, che nell'uniTicket originale non c'è: tiene il numero della
 * conversazione nel browser e aggiunge a ogni messaggio il modulo aperto e i dati dell'utente.
 */
export function createBackend({
  agent,
  form,
  user,
  loadThread,
  saveThread,
  now = Date.now,
}: Backend): typeof fetch {
  const owner = async () => {
    const { first_name, last_name, email } = await user();
    return [first_name, last_name, email].join("|");
  };
  const use = async (id: string) => saveThread({ id, owner: await owner(), usedAt: now() });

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
      const extra = { user: { ...(await user()), memory: NO_MEMORY }, form_schema: form() };
      return agent(
        {
          path: "/extension/conversation",
          method: "POST",
          body: JSON.stringify({ ...body, ...extra }),
        },
        init?.signal,
      );
    }
    return json({ detail: "Nell'estensione questa funzione non c'è ancora." }, 501);
  };
}
