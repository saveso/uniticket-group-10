import { AGENT_PORT, type AgentReply, type AgentRequest } from "./messages";

export type AgentFetch = (request: AgentRequest, signal?: AbortSignal | null) => Promise<Response>;

/** Una richiesta all'agente attraverso il service worker, con la risposta che arriva un pezzo alla volta. */
export const agentFetch: AgentFetch = (request, signal) =>
  new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason);
    const port = chrome.runtime.connect({ name: AGENT_PORT });
    const encoder = new TextEncoder();
    let stream: ReadableStreamDefaultController<Uint8Array> | null = null;
    let finished = false;

    const finish = (error?: unknown) => {
      if (finished) return;
      finished = true;
      if (error === undefined) stream?.close();
      else if (stream) stream.error(error);
      else reject(error);
      port.disconnect();
    };

    signal?.addEventListener("abort", () => finish(signal.reason), { once: true });
    port.onDisconnect.addListener(() => finish(new Error("L'agente non risponde")));
    port.onMessage.addListener((reply: AgentReply) => {
      if (finished) return;
      if (reply.type === "start") {
        const body = new ReadableStream<Uint8Array>({
          start: (controller) => {
            stream = controller;
          },
          cancel: () => finish(),
        });
        resolve(
          new Response(body, {
            status: reply.status,
            headers: { "Content-Type": reply.contentType },
          }),
        );
      } else if (reply.type === "chunk") stream?.enqueue(encoder.encode(reply.text));
      else finish(reply.type === "end" ? undefined : new Error("L'agente non risponde"));
    });
    port.postMessage(request);
  });
