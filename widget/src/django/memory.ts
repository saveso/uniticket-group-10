import { createContext, useContext } from "react";

/**
 * La memoria dell'assistente: i dati che l'utente gli chiede di ricordare per i prossimi moduli.
 * La tiene Django; il widget la legge e la scrive con il token CSRF, dalle impostazioni della chat e quando l'agente
 * decide di ricordare un dato o di accenderla dopo il sì dell'utente.
 */
export const MEMORY_URL = "/api/assistant/memory/";

export interface RememberedValue {
  key: string;
  label: string;
  value: string;
}

export interface MemoryState {
  enabled: boolean;
  asked: boolean;
  values: RememberedValue[];
}

/** La memoria come la manda Django; null se la risposta non è ben fatta. */
export function readMemory(data: unknown): MemoryState | null {
  if (typeof data !== "object" || data === null) return null;
  const { enabled, asked, values } = data as Record<string, unknown>;
  if (typeof enabled !== "boolean" || typeof asked !== "boolean" || !Array.isArray(values))
    return null;
  return {
    enabled,
    asked,
    values: values.filter(
      (item): item is RememberedValue =>
        typeof item === "object" &&
        item !== null &&
        typeof item.key === "string" &&
        typeof item.label === "string" &&
        typeof item.value === "string",
    ),
  };
}

async function send(request: typeof fetch, url: string, init?: RequestInit): Promise<MemoryState> {
  const response = await request(url, init);
  if (!response.ok) throw new Error(`Memory request failed: ${response.status}`);
  const state = readMemory(await response.json());
  if (!state) throw new Error("Invalid memory response");
  return state;
}

function writing(method: string, body?: unknown): RequestInit {
  return body === undefined
    ? { method }
    : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

/** Le operazioni sulla memoria, con la fetch di Django (sessione e token CSRF). */
export function memoryApi(request: typeof fetch) {
  return {
    read: () => send(request, MEMORY_URL),
    setEnabled: (enabled: boolean) => send(request, MEMORY_URL, writing("POST", { enabled })),
    remember: (key: string, value: string) =>
      send(request, `${MEMORY_URL}values/`, writing("POST", { key, value })),
    forget: (key: string) =>
      send(request, `${MEMORY_URL}values/${encodeURIComponent(key)}/`, writing("DELETE")),
    forgetAll: () => send(request, MEMORY_URL, writing("DELETE")),
  };
}

export type MemoryApi = ReturnType<typeof memoryApi>;

export const MemoryContext = createContext<MemoryApi | null>(null);
export const useMemoryApi = () => useContext(MemoryContext);
