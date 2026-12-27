/**
 * Il file di un documento mandato in chat. uniTicket ricarica la pagina quando si apre un modulo: senza tenerlo da parte,
 * l'assistente non potrebbe più metterlo nel campo allegato.
 */
export interface SavedFile {
  owner: string;
  thread: string;
  name: string;
  type: string;
  content: string;
}

// come il limite di chi lo legge (uniticket/extensions/assistant/document.py)
export const MAX_FILE = 10 * 1024 * 1024;
const PIECE = 0x8000;

/** I messaggi e lo spazio dell'estensione portano solo testo. */
export async function toBase64(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += PIECE)
    binary += String.fromCharCode(...bytes.subarray(i, i + PIECE));
  return btoa(binary);
}

/** Il file tenuto da parte, solo se è di questa persona e di questa conversazione. */
export function fileOf(saved: SavedFile | null, owner: string | null, thread?: string): File | null {
  if (!saved || saved.owner !== owner || saved.thread !== thread) return null;
  const bytes = Uint8Array.from(atob(saved.content), (char) => char.charCodeAt(0));
  return new File([bytes], saved.name, { type: saved.type });
}
