// I messaggi tra la pagina e il service worker, che è l'unico a parlare con l'agente.
export const AGENT_PORT = "agent";
export type AgentRequest = { path: string; method: "GET" | "POST"; body?: string };
export type AgentReply =
  | { type: "start"; status: number; contentType: string }
  | { type: "chunk"; text: string }
  | { type: "end" }
  | { type: "error" };

const PATHS = /^\/extension\/(document|answer\/[0-9a-f]{32}|conversation(\/[0-9a-f-]{36}\/messages)?)$/;
/** La pagina può chiedere solo conversazioni, documenti e risposte: nient'altro di quello che c'è all'indirizzo dell'agente. */
export const allowed = (path: unknown): path is string =>
  typeof path === "string" && PATHS.test(path);
