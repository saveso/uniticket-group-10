import { AuiIf, ThreadPrimitive } from "@assistant-ui/react";
import { ArrowDown } from "lucide-react";
import { useI18n } from "../i18n";
import { AssistantMessage } from "./message/assistant-message";
import { UserMessage } from "./message/user-message";
import { ChatComposer } from "./chat-composer";
import { ChatLoading } from "./chat-loading";
import { FollowUpSuggestions } from "./follow-up-suggestions";

// Un testo fisso, non una risposta del modello: si apre subito e non può promettere cose che l'assistente non fa.
const ABILITIES = [
  ["Trovare la richiesta giusta,", "anche da un PDF o da una foto che alleghi"],
  ["Compilare il modulo", "insieme a te: l'invio lo fai sempre tu"],
  ["Sapere a che punto sono", "le richieste che hai già inviato"],
  ["Cercare informazioni", "sui siti dell'UniCal"],
  ["Ricordare i tuoi dati", "per i prossimi moduli, se vuoi"],
] as const;

/** Organizza la conversazione: benvenuto, messaggi, attesa, errori e composer. */
export function ChatThread({ hidden }: { hidden?: boolean }) {
  const t = useI18n();
  return (
    <ThreadPrimitive.Root className="assistant-thread" hidden={hidden}>
      <ThreadPrimitive.Viewport
        className="assistant-messages"
        role="log"
        aria-label={t("Assistente")}
      >
        <AuiIf condition={(s) => s.thread.isEmpty}>
          <div className="assistant-msg assistant-msg--assistant">
            <span className="assistant-author">{t("Assistente")}</span>
            <p>
              {t(
                'Ciao! Dimmi di cosa hai bisogno, per esempio: "Ho bisogno di un certificato di iscrizione".',
              )}
            </p>
            <details className="assistant-abilities">
              <summary>{t("Cosa posso chiederti?")}</summary>
              <ul>
                {ABILITIES.map(([what, how]) => (
                  <li key={what}>
                    <strong>{t(what)}</strong> {t(how)}
                  </li>
                ))}
              </ul>
            </details>
          </div>
        </AuiIf>
        <ThreadPrimitive.Messages>
          {({ message }) => (message.role === "user" ? <UserMessage /> : <AssistantMessage />)}
        </ThreadPrimitive.Messages>
        <FollowUpSuggestions />
        <ChatLoading />
        <ThreadPrimitive.ScrollToBottom
          behavior="auto"
          className="assistant-jump"
          aria-label={t("Vai agli ultimi messaggi")}
        >
          <ArrowDown aria-hidden="true" />
        </ThreadPrimitive.ScrollToBottom>
      </ThreadPrimitive.Viewport>
      <ChatComposer />
    </ThreadPrimitive.Root>
  );
}
