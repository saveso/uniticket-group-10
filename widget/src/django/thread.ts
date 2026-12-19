import { ExportedMessageRepository, type ThreadHistoryAdapter } from "@assistant-ui/react";

/** Un pezzo di un turno dell'assistente salvato: un testo, oppure la card di un tool con il suo risultato. */
export type SavedPart =
  | { type: "text"; text: string }
  | { type: "tool"; id: string; name: string; result: string };

/** Un messaggio di una conversazione salvata, come lo manda Django, con l'id dell'agente. */
export type SavedMessage =
  | { id: string; role: "user"; text: string }
  | { id: string; role: "assistant"; parts: SavedPart[] };

/**
 * Il risultato di un tool rimesso in chat da una conversazione ripresa: segnato, perché la sua card si mostri e basta.
 * La card di set_field scrive il valore nella pagina quando compare: ripresa, riscriverebbe campi che l'utente può aver
 * cambiato, e quella di attach_document non ha più il file.
 */
export function restoredResult(result: string): unknown {
  try {
    const value: unknown = JSON.parse(result);
    return typeof value === "object" && value !== null && !Array.isArray(value)
      ? { ...value, restored: true }
      : value;
  } catch {
    return result;
  }
}

/** Se il risultato viene da una conversazione ripresa: la sua card non deve toccare la pagina. */
export function isRestored(result: unknown): boolean {
  return (
    typeof result === "object" &&
    result !== null &&
    (result as { restored?: unknown }).restored === true
  );
}

function readPart(part: unknown): SavedPart | null {
  if (typeof part !== "object" || part === null) return null;
  const item = part as Record<string, unknown>;
  if (item.type === "text" && typeof item.text === "string")
    return { type: "text", text: item.text };
  if (
    item.type === "tool" &&
    typeof item.id === "string" &&
    typeof item.name === "string" &&
    typeof item.result === "string"
  )
    return { type: "tool", id: item.id, name: item.name, result: item.result };
  return null;
}

// Django crea le conversazioni e controlla di chi sono.
export async function createThread(request: typeof fetch): Promise<string> {
  const response = await request("/api/assistant/thread/new/", { method: "POST" });

  if (!response.ok) {
    throw new Error("Failed to create assistant thread");
  }

  const data: { thread_id: string } = await response.json();

  if (!data.thread_id) {
    throw new Error("Missing thread_id");
  }

  return data.thread_id;
}

/** L'ultima conversazione dell'utente, se è recente; null se non c'è o Django non risponde. */
export async function currentThread(request: typeof fetch): Promise<string | null> {
  try {
    const response = await request("/api/assistant/thread/current/");
    if (!response.ok) return null;
    const data: unknown = await response.json();
    const id = (data as { thread_id?: unknown } | null)?.thread_id;
    return typeof id === "string" && id ? id : null;
  } catch {
    return null;
  }
}

/** La conversazione da usare all'apertura: l'ultima recente, altrimenti una nuova. */
export async function startThread(request: typeof fetch): Promise<string> {
  return (await currentThread(request)) ?? createThread(request);
}

/** Solo i messaggi ben fatti della risposta di Django. */
export function readSavedMessages(data: unknown): SavedMessage[] {
  const messages = (data as { messages?: unknown } | null)?.messages;
  if (!Array.isArray(messages)) return [];
  const saved: SavedMessage[] = [];
  for (const item of messages) {
    if (typeof item !== "object" || item === null || typeof item.id !== "string") continue;
    if (item.role === "user" && typeof item.text === "string") {
      saved.push({ id: item.id, role: "user", text: item.text });
    } else if (item.role === "assistant" && Array.isArray(item.parts)) {
      const parts = item.parts.map(readPart).filter((part: SavedPart | null) => part !== null);
      if (parts.length) saved.push({ id: item.id, role: "assistant", parts });
    }
  }
  return saved;
}

/** Un messaggio salvato come lo vuole la chat: i testi come testi, i tool come card con il risultato segnato. */
function asThreadMessage(message: SavedMessage) {
  if (message.role === "user")
    return { id: message.id, role: "user" as const, content: message.text };
  return {
    id: message.id,
    role: "assistant" as const,
    content: message.parts.map((part) =>
      part.type === "text"
        ? { type: "text" as const, text: part.text }
        : {
            type: "tool-call" as const,
            toolCallId: part.id,
            toolName: part.name,
            args: {},
            result: restoredResult(part.result),
          },
    ),
  };
}

/**
 * I messaggi di una conversazione salvata, con le loro card, per mostrarli quando il widget la riprende.
 *
 * Tengono l'id dell'agente: con il messaggio dopo il widget li rimanda, e l'agente li riconosce invece di
 * prenderli per nuovi. Si salvano già sul server, quindi `append` non fa niente. Se la lettura non riesce la
 * conversazione riparte vuota: il server la ricorda comunque.
 */
export function threadHistory(request: typeof fetch, threadId: string): ThreadHistoryAdapter {
  return {
    async load() {
      try {
        const response = await request(
          `/api/assistant/thread/${encodeURIComponent(threadId)}/messages/`,
        );
        const messages = response.ok ? readSavedMessages(await response.json()) : [];
        return ExportedMessageRepository.fromArray(messages.map(asThreadMessage));
      } catch {
        return ExportedMessageRepository.fromArray([]);
      }
    },
    async append() {},
  };
}
