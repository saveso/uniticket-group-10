import { createContext, useContext } from "react";

/** Un documento letto da Django: il testo va all'agente con il messaggio successivo, il file non si salva. */
export type AttachedDocument = { name: string; pages: number; text: string };

export const DOCUMENT_URL = "/api/assistant/document/";

/** Manda il PDF a Django e ne riceve il testo. Gli errori hanno già il messaggio da mostrare all'utente. */
export async function readDocument(request: typeof fetch, file: File): Promise<AttachedDocument> {
  const body = new FormData();
  body.append("file", file);
  const response = await request(DOCUMENT_URL, { method: "POST", body });
  const data: unknown = await response.json().catch(() => null);
  const detail =
    data && typeof data === "object" ? (data as { detail?: unknown }).detail : undefined;
  if (!response.ok) {
    throw new Error(
      typeof detail === "string" && detail ? detail : "Non riesco a leggere il documento.",
    );
  }
  const { name, pages, text } = (data ?? {}) as Partial<AttachedDocument>;
  if (typeof name !== "string" || typeof text !== "string" || !text) {
    throw new Error("Non riesco a leggere il documento.");
  }
  return { name, pages: Number.isInteger(pages) ? Number(pages) : 0, text };
}

/** Il documento scelto e non ancora mandato: con il testo c'è il file, che serve se va allegato al modulo. */
export type PendingDocument = AttachedDocument & { file: File };

export type DocumentState = {
  attached: PendingDocument | null;
  reading: boolean;
  error: string;
  attach: (file: File) => void;
  remove: () => void;
  /** Il file dell'ultimo documento mandato all'agente: resta solo in memoria, finché la pagina è aperta. */
  sentFile: () => File | null;
};

export const DocumentContext = createContext<DocumentState>({
  attached: null,
  reading: false,
  error: "",
  attach: () => {},
  remove: () => {},
  sentFile: () => null,
});

export const useDocumentContext = () => useContext(DocumentContext);
