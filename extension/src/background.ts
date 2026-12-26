import { AGENT_PORT, allowed, type AgentReply, type AgentRequest } from "./messages";

// Il file di un documento sta qui, in memoria finché Chrome è aperto: lo mette e lo riprende la pagina.
chrome.storage.session.setAccessLevel({ accessLevel: "TRUSTED_AND_UNTRUSTED_CONTEXTS" });

/** Fa la richiesta all'agente e manda la risposta alla pagina un pezzo alla volta. Non passa nessun cookie. */
async function forward(
  request: AgentRequest,
  signal: AbortSignal,
  reply: (message: AgentReply) => void,
) {
  const response = await fetch(`${AGENT_URL}${request.path}`, {
    method: request.method,
    body: request.body,
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    credentials: "omit",
    redirect: "error",
    signal,
  });
  reply({
    type: "start",
    status: response.status,
    contentType: response.headers.get("Content-Type") ?? "",
  });
  if (response.body) {
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    for (let part = await reader.read(); !part.done; part = await reader.read())
      reply({ type: "chunk", text: part.value });
  }
  reply({ type: "end" });
}

chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== AGENT_PORT || port.sender?.id !== chrome.runtime.id) return port.disconnect();
  const abort = new AbortController();
  const reply = (message: AgentReply) => {
    if (!abort.signal.aborted) port.postMessage(message);
  };
  port.onDisconnect.addListener(() => abort.abort());
  port.onMessage.addListener((request: AgentRequest) => {
    if (!allowed(request?.path)) return reply({ type: "error" });
    forward(request, abort.signal, reply).catch(() => reply({ type: "error" }));
  });
});
