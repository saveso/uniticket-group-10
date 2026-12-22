import { ActionBarPrimitive, MessagePrimitive, useAuiState } from "@assistant-ui/react";
import { useI18n } from "../../i18n";
import { MarkdownText } from "../markdown-text";
import { ToolFallback } from "../tools/tool-fallback";

export function AssistantMessage() {
  const t = useI18n();
  const isMessageComplete = useAuiState((s) => s.message.status?.type === "complete"); // https://www.assistant-ui.com/docs/primitives/message#render-after-stream-completes
  return (
    <MessagePrimitive.Root className="assistant-msg assistant-msg--assistant">
      <span className="assistant-author">{t("Assistente")}</span>
      <div className="assistant-msg-parts">
        <MessagePrimitive.Parts>
          {/* https://www.assistant-ui.com/docs/primitives/message#core-concepts */}
          {({ part }) => {
            if (part.type === "text") return <MarkdownText />;
            if (part.type === "tool-call") {
              // Se non registri il renderer del tool dentro tool.tsx viene mostrato quello di fallback
              if (!part.toolUI) return <ToolFallback {...part} />;
              // Only the cards wait for the text: set_field fills the form as soon as its result arrives.
              if (!isMessageComplete && part.toolName === "suggest_tickets") return <></>;
              return <div className="assistant-tool-ui">{part.toolUI}</div>;
            }
            return null;
          }}
        </MessagePrimitive.Parts>
      </div>
      <MessagePrimitive.Error>
        <p className="assistant-error" role="alert">
          {t("Non riesco a rispondere in questo momento. Riprova tra poco.")}
        </p>
        <ActionBarPrimitive.Root>
          <ActionBarPrimitive.Reload className="assistant-retry">
            {t("Riprova")}
          </ActionBarPrimitive.Reload>
        </ActionBarPrimitive.Root>
      </MessagePrimitive.Error>
    </MessagePrimitive.Root>
  );
}
