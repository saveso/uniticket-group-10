import { createContext, useContext } from "react";

/**
 * Un documento letto da Django: il testo va all'agente con il messaggio successivo, il file non si salva.
 * `ocr` dice che il testo viene da una scansione o da una foto, e può avere errori di lettura.
 */
export type AttachedDocument = { name: string; pages: number; text: string; ocr: boolean };

export const DOCUMENT_URL = "/api/assistant/document/";
/** I file che Django sa leggere: PDF, anche scansionati, e foto in JPEG o PNG. */
export const DOCUMENT_TYPES = "application/pdf,.pdf,image/jpeg,.jpg,.jpeg,image/png,.png";

/** Manda il documento a Django e ne riceve il testo. Gli errori hanno già il messaggio da mostrare all'utente. */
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
  const { name, pages, text, ocr } = (data ?? {}) as Partial<AttachedDocument>;
  if (typeof name !== "string" || typeof text !== "string" || !text) {
    throw new Error("Non riesco a leggere il documento.");
  }
  return { name, pages: Number.isInteger(pages) ? Number(pages) : 0, text, ocr: ocr === true };
}

/** Il documento scelto e non ancora mandato: con il testo c'è il file, che serve se va allegato al modulo. */
export type PendingDocument = AttachedDocument & { file: File };

/**
 * Manda un messaggio all'agente con lo stato del modulo e il documento allegato. `onSent` parte solo se la richiesta è
 * stata accettata: se l'agente non risponde il documento resta allegato, e "Riprova" lo rimanda.
 */
export async function sendToAgent(
  request: typeof fetch,
  input: Parameters<typeof fetch>[0],
  init: RequestInit | undefined,
  form: object,
  attached: PendingDocument | null,
  onSent: (sent: PendingDocument) => void,
): Promise<Response> {
  const body = JSON.parse(String(init?.body ?? "{}"));
  const document = attached && {
    document: {
      name: attached.name,
      text: attached.text,
      ...(attached.ocr ? { ocr: true } : {}),
    },
  };
  const response = await request(input, {
    ...init,
    body: JSON.stringify({ ...body, state: { ...body.state, ...form, ...document } }),
  });
  if (attached && response.ok) onSent(attached);
  return response;
}

export type DocumentState = {
  /** Se c'è chi legge i documenti: senza, il pulsante per allegarli non si mostra. */
  enabled: boolean;
  attached: PendingDocument | null;
  reading: boolean;
  error: string;
  attach: (file: File) => void;
  remove: () => void;
  /** Il file dell'ultimo documento mandato all'agente: resta solo in memoria, finché la pagina è aperta. */
  sentFile: () => File | null;
};

export const DocumentContext = createContext<DocumentState>({
  enabled: true,
  attached: null,
  reading: false,
  error: "",
  attach: () => {},
  remove: () => {},
  sentFile: () => null,
});

export const useDocumentContext = () => useContext(DocumentContext);
