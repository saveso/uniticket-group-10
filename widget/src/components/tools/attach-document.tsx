import { useEffect, useRef, useState } from "react";
import type { ToolCallMessagePartComponent } from "@assistant-ui/react";
import { z } from "zod";
import { useDocumentContext } from "../../django/document";
import { isRestored } from "../../django/thread";
import { isFormOpen } from "../../django/use-ticket-form";
import { OTHER_FORM, ToolFallback } from "./tool-fallback";

// uniTicket non accetta allegati con un nome più lungo (ATTACH_NAME_MAX_LEN nelle impostazioni).
export const MAX_ATTACHMENT_NAME = 50;

const attachResultSchema = z.object({
  ok: z.literal(true),
  category_id: z.number().nullish(),
  field_id: z.string().min(1),
  name: z.string(),
});

export function readAttachResult(value: unknown): z.infer<typeof attachResultSchema> | null {
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch {
      return null;
    }
  }
  const result = attachResultSchema.safeParse(value);
  return result.success ? result.data : null;
}

/** Il nome accorciato a quello che uniTicket accetta, tenendo l'estensione. */
export function shortFileName(name: string, max = MAX_ATTACHMENT_NAME): string {
  if (name.length <= max) return name;
  const dot = name.lastIndexOf(".");
  const extension = dot > 0 && name.length - dot <= 6 ? name.slice(dot) : "";
  return name.slice(0, max - extension.length).trimEnd() + extension;
}

/**
 * Mette il file nel campo allegato del modulo aperto, come se l'utente l'avesse scelto. Il file non va a nessun
 * server: uniTicket lo riceve quando l'utente invia il modulo. Ritorna false se il campo non c'è.
 */
export function attachFileToField(
  fieldId: string,
  file: File,
  root: ParentNode = document,
): boolean {
  const container =
    typeof Document !== "undefined" && root instanceof Document
      ? root.getElementById("assistant-page-content")
      : root;
  if (!container || typeof DataTransfer === "undefined") return false;
  const input = Array.from(container.querySelectorAll<HTMLInputElement>('input[type="file"]')).find(
    (el) => !el.disabled && (el.name === fieldId || el.id === `id_${fieldId}`),
  );
  if (!input) return false;
  const named =
    file.name.length > MAX_ATTACHMENT_NAME
      ? new File([file], shortFileName(file.name), { type: file.type })
      : file;
  const transfer = new DataTransfer();
  transfer.items.add(named);
  input.files = transfer.files;
  input.dispatchEvent(new Event("change", { bubbles: true }));
  return input.files?.length === 1;
}

/** Allega il documento dato in chat quando l'agente lo chiede, dopo il sì dell'utente; altrimenti "non riuscita". */
export const AttachDocumentTool: ToolCallMessagePartComponent = (props) => {
  const documents = useDocumentContext();
  const appliedKeyRef = useRef<string | null>(null);
  const [notApplied, setNotApplied] = useState(false);
  const [otherForm, setOtherForm] = useState(false);
  const parsed = props.isError ? null : readAttachResult(props.result);
  const refused = props.result !== undefined && parsed === null;

  useEffect(() => {
    // ripresa da una conversazione salvata: la card si mostra, la pagina non si tocca
    if (!parsed || isRestored(props.result)) return;
    const key = `${props.toolCallId}:${parsed.field_id}`;
    if (appliedKeyRef.current === key) return;
    appliedKeyRef.current = key;
    const file = documents.sentFile();
    const open = isFormOpen(parsed.category_id);
    setOtherForm(!open);
    setNotApplied(!file || !open || !attachFileToField(parsed.field_id, file));
  }, [parsed, props.toolCallId, documents]);

  return (
    <ToolFallback
      {...props}
      isError={Boolean(props.isError) || refused || notApplied}
      note={otherForm ? OTHER_FORM : undefined}
    />
  );
};
