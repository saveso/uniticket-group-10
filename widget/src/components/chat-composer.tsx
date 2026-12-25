import { useEffect, useRef } from "react";
import { ComposerPrimitive, useAui, useAuiState } from "@assistant-ui/react";
import { ArrowUp, FileText, Paperclip, Square, X } from "lucide-react";
import { useI18n } from "../i18n";
import { useTicketFormContext } from "../django/use-ticket-form";
import { DOCUMENT_TYPES, useDocumentContext } from "../django/document";

/** Gestisce input, invio, stop, il documento allegato ed errori di caricamento dei moduli. */
// https://www.assistant-ui.com/docs/primitives/composer
export function ChatComposer() {
  const t = useI18n();
  const running = useAuiState((s) => s.thread.isRunning);
  const form = useTicketFormContext();
  const document = useDocumentContext();
  const picker = useRef<HTMLInputElement>(null);
  const aui = useAui();
  // Con un modulo aperto il documento serve a compilarlo, altrimenti a trovare la richiesta adatta.
  const formOpen = Boolean(form.selectedCategory);
  const attachLabel = formOpen
    ? t("Allega un documento da cui prendere i dati")
    : t("Allega un documento per trovare la richiesta adatta");
  const findRequest = t("Trova la richiesta adatta a questo documento");
  const attachedName = document.attached?.name;
  // Chi ha solo il documento non sa cosa scrivere: il messaggio è già pronto. Se toglie il documento, va via anche quello.
  useEffect(() => {
    const { text } = aui.composer().getState();
    if (attachedName && !formOpen && !text.trim()) aui.composer().setText(findRequest);
    if (!attachedName && text === findRequest) aui.composer().setText("");
  }, [aui, attachedName, formOpen, findRequest]);
  const placeholder = document.attached
    ? t("Scrivi cosa fare con il documento…")
    : t("Scrivi la tua richiesta…");
  return (
    <>
      {form.error && (
        <p className="assistant-status assistant-error" role="alert">
          {form.error}
        </p>
      )}
      {document.error && (
        <p className="assistant-status assistant-error" role="alert">
          {document.error}
        </p>
      )}
      {document.reading && (
        <p className="assistant-status" role="status">
          {t("Leggo il documento…")}
        </p>
      )}
      {document.attached && (
        <p className="assistant-document">
          <FileText aria-hidden="true" />
          <span>{document.attached.name}</span>
          <button type="button" onClick={document.remove} aria-label={t("Togli il documento")}>
            <X aria-hidden="true" />
          </button>
        </p>
      )}
      <ComposerPrimitive.Root className="assistant-form">
        <div className="assistant-compose">
          {document.enabled && (
            <>
              <button
                type="button"
                className="assistant-attach"
                aria-label={attachLabel}
                title={attachLabel}
                disabled={running || document.reading}
                onClick={() => picker.current?.click()}
              >
                <Paperclip aria-hidden="true" />
              </button>
              <input
                ref={picker}
                type="file"
                accept={DOCUMENT_TYPES}
                hidden
                onChange={(event) => {
                  const file = event.currentTarget.files?.[0];
                  event.currentTarget.value = "";
                  if (file) document.attach(file);
                }}
              />
            </>
          )}
          <ComposerPrimitive.Input
            rows={1}
            maxLength={500}
            placeholder={placeholder}
            aria-label={placeholder}
          />
          {running ? (
            <ComposerPrimitive.Cancel className="assistant-send" aria-label={t("Interrompi")}>
              <Square aria-hidden="true" />
            </ComposerPrimitive.Cancel>
          ) : (
            <ComposerPrimitive.Send className="assistant-send" aria-label={t("Invia")}>
              <ArrowUp aria-hidden="true" />
            </ComposerPrimitive.Send>
          )}
        </div>
      </ComposerPrimitive.Root>
    </>
  );
}
