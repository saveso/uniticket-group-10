import type { FC } from "react";
import type { ToolCallMessagePartProps } from "@assistant-ui/react";
import { Check, Clock, LoaderCircle, Pause, X } from "lucide-react";
import { useI18n } from "../../i18n";

const stateIcons = {
  "In corso…": LoaderCircle,
  Completata: Check,
  "Non riuscita": X,
  Interrotta: Pause,
  "In attesa": Clock,
};

/** Perché un valore non è finito nella pagina: l'utente ha cambiato modulo mentre l'assistente rispondeva. */
export const OTHER_FORM = "Non scritto: era per il modulo che avevi aperto prima";

/** Mostra nome e stato tradotti dei tool senza risultati visualizzabili con un renderer dedicato. `note` spiega lo stato. */
export const ToolFallback: FC<ToolCallMessagePartProps & { note?: string }> = ({
  toolName,
  status,
  isError,
  note,
}) => {
  const t = useI18n();
  const labelKey = `tool.${toolName}`;
  const label = t(labelKey);
  if (!label || label === labelKey) return null;
  const state =
    isError || (status.type === "incomplete" && status.reason === "error")
      ? "Non riuscita"
      : status.type === "running"
        ? "In corso…"
        : status.type === "complete"
          ? "Completata"
          : status.type === "incomplete"
            ? "Interrotta"
            : "In attesa";
  return (
    <div className="assistant-tool" role="status" data-error={state === "Non riuscita"}>
      <span className="assistant-tool-icon" aria-hidden="true" title={t(state)}>
        {Object.entries(stateIcons).map(([name, Icon]) => (
          <Icon
            key={name}
            data-active={state === name}
            className={name === "In corso…" ? "assistant-tool-spinner" : undefined}
          />
        ))}
      </span>
      <span>{label}</span>
      <span className="assistant-tool-state" data-hidden={!note && state !== "Interrotta"}>
        {t(note ?? state)}
      </span>
    </div>
  );
};
