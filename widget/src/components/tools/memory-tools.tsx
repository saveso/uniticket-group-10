import { useEffect, useRef, useState } from "react";
import type { ToolCallMessagePartComponent, ToolCallMessagePartProps } from "@assistant-ui/react";
import { z } from "zod";
import { useMemoryApi, type MemoryApi } from "../../django/memory";
import { isRestored } from "../../django/thread";
import { ToolFallback } from "./tool-fallback";

const rememberSchema = z.object({
  ok: z.literal(true),
  key: z.string().min(1),
  value: z.string().min(1),
});
const switchSchema = z.object({ ok: z.literal(true), enabled: z.boolean() });

function parse<T>(schema: z.ZodType<T>, value: unknown): T | null {
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch {
      return null;
    }
  }
  const result = schema.safeParse(value);
  return result.success ? result.data : null;
}

export const readRememberResult = (value: unknown) => parse(rememberSchema, value);
export const readSwitchResult = (value: unknown) => parse(switchSchema, value);

/**
 * Scrive in Django quello che l'agente ha deciso, una volta sola per chiamata, come set_field fa con la pagina.
 * Una card ripresa da una conversazione salvata si mostra e basta. Ritorna se la card va segnata come non riuscita.
 */
function useMemoryWrite<T>(
  props: ToolCallMessagePartProps,
  read: (value: unknown) => T | null,
  write: (api: MemoryApi, result: T) => Promise<unknown>,
): boolean {
  const api = useMemoryApi();
  const appliedKeyRef = useRef<string | null>(null);
  const [failed, setFailed] = useState(false);
  const parsed = props.isError ? null : read(props.result);
  const refused = props.result !== undefined && parsed === null;

  useEffect(() => {
    if (!parsed || !api || isRestored(props.result)) return;
    const key = `${props.toolCallId}:${JSON.stringify(parsed)}`;
    if (appliedKeyRef.current === key) return;
    appliedKeyRef.current = key;
    write(api, parsed).then(
      () => setFailed(false),
      () => setFailed(true),
    );
  });

  return Boolean(props.isError) || refused || failed;
}

/** Ricorda un dato quando l'agente lo decide, a memoria accesa. */
export const RememberTool: ToolCallMessagePartComponent = (props) => {
  const failed = useMemoryWrite(props, readRememberResult, (api, result) =>
    api.remember(result.key, result.value),
  );
  return <ToolFallback {...props} isError={failed} />;
};

/** Accende o spegne la memoria dopo la risposta dell'utente alla domanda dell'assistente. */
export const SetMemoryTool: ToolCallMessagePartComponent = (props) => {
  const failed = useMemoryWrite(props, readSwitchResult, (api, result) =>
    api.setEnabled(result.enabled),
  );
  return <ToolFallback {...props} isError={failed} />;
};
