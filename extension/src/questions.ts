import type { TicketQuestion } from "./tickets";

export type PageQuestion = TicketQuestion & { id: string };

/** La domanda dentro un evento della risposta, se è una domanda alla pagina (agent/app/client/page_questions.py). */
function questionIn(event: string): PageQuestion | null {
  if (!event.includes('"page_question"')) return null;
  const { type, name, value } = JSON.parse(event.replace(/^data: /, ""));
  return type === "CUSTOM" && name === "page_question" ? value : null;
}

/**
 * Le domande che l'agente fa alla pagina mentre risponde: le toglie dalla risposta, che va al widget, e le passa a `ask`.
 * Gli eventi sono separati da una riga vuota, e un pezzo della risposta può finire a metà di un evento.
 */
export function takeQuestions(ask: (question: PageQuestion) => void): TransformStream {
  const decoder = new TextDecoder();
  const encoder = new TextEncoder();
  let rest = "";
  return new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, out) {
      const events = (rest + decoder.decode(chunk, { stream: true })).split("\n\n");
      rest = events.pop()!;
      for (const event of events) {
        const question = questionIn(event);
        if (question) ask(question);
        else out.enqueue(encoder.encode(`${event}\n\n`));
      }
    },
    flush: (out) => out.enqueue(encoder.encode(rest)),
  });
}
