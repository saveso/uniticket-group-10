import { ExportedMessageRepository, type ThreadHistoryAdapter } from "@assistant-ui/react";

/** Un messaggio di una conversazione salvata, come lo manda Django: id dell'agente, chi l'ha scritto e testo. */
export interface SavedMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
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
  return messages.filter(
    (item): item is SavedMessage =>
      typeof item === "object" &&
      item !== null &&
      typeof item.id === "string" &&
      (item.role === "user" || item.role === "assistant") &&
      typeof item.text === "string",
  );
}

/**
 * I messaggi di una conversazione salvata, per mostrarli quando il widget la riprende.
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
        return ExportedMessageRepository.fromArray(
          messages.map((message) => ({
            id: message.id,
            role: message.role,
            content: message.text,
          })),
        );
      } catch {
        return ExportedMessageRepository.fromArray([]);
      }
    },
    async append() {},
  };
}
