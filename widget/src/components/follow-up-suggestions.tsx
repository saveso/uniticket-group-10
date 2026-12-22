import { AuiIf, ThreadPrimitive, useAuiState, type ThreadSuggestion } from "@assistant-ui/react";
import type { HttpAgent } from "@ag-ui/client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { useI18n } from "../i18n";

const suggestionsSchema = z.object({
  suggestions: z
    .array(
      z.object({
        title: z.string().trim().min(1).max(32),
        prompt: z.string().trim().min(1).max(500),
      }),
    )
    .max(5),
});

export function readFollowUpSuggestions(value: unknown): ThreadSuggestion[] | null {
  const result = suggestionsSchema.safeParse(value);
  return result.success ? result.data.suggestions : null;
}

/** I pulsanti di un modulo appena aperto: lo studente vede che può chiedere aiuto, senza chiamare il modello. */
export function formSuggestions(t: (key: string) => string): ThreadSuggestion[] {
  return [
    { title: t("Aiutami a compilarlo"), prompt: t("Aiutami a compilare questo modulo") },
    { title: t("Cosa mi serve?"), prompt: t("Cosa mi serve per presentare questo modulo?") },
  ];
}

export function useFollowUpSuggestions(agent: HttpAgent, openForm: string) {
  const [suggestions, setSuggestions] = useState<ThreadSuggestion[]>([]);
  const t = useI18n();

  useEffect(() => {
    setSuggestions([]);
    const subscription = agent.subscribe({
      onRunStartedEvent: () => setSuggestions([]),
      onCustomEvent: ({ event }) => {
        if (event.name !== "follow_up_suggestions") return;
        const next = readFollowUpSuggestions(event.value);
        if (next) setSuggestions(next);
      },
    });
    return () => subscription.unsubscribe();
  }, [agent]);

  // anche in una conversazione nuova; uscendo dal modulo spariscono: non c'è più niente da compilare
  useEffect(() => {
    setSuggestions(openForm ? formSuggestions(t) : []);
  }, [agent, openForm, t]);

  return suggestions;
}

// https://www.assistant-ui.com/docs/guides/suggestions#rendering-runtime-suggestions
export function FollowUpSuggestions() {
  const suggestions = useAuiState((s) => s.thread.suggestions);
  return (
    // anche a chat vuota: chi apre un modulo dai menu di uniTicket vede subito che può chiedere aiuto
    <AuiIf condition={(s) => !s.thread.isRunning && s.thread.suggestions.length > 0}>
      <div className="assistant-suggestions">
        {suggestions.map((suggestion, index) => (
          <ThreadPrimitive.Suggestion
            key={index}
            className="assistant-suggestion"
            prompt={suggestion.prompt}
            send
          >
            {suggestion.title ?? suggestion.prompt}
          </ThreadPrimitive.Suggestion>
        ))}
      </div>
    </AuiIf>
  );
}
