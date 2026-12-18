/** I file scelti nei campi allegato di un modulo mandato a uniTicket, con l'indirizzo della sua pagina. */
export interface SentFiles {
  url: string;
  files: Map<string, File[]>;
}

/** Si segna i file dei campi allegato del modulo che sta per partire; null se non ce n'è. */
export function rememberFiles(form: ParentNode, url: string): SentFiles | null {
  const files = new Map<string, File[]>();
  form.querySelectorAll<HTMLInputElement>('input[type="file"]').forEach((input) => {
    const chosen = Array.from(input.files ?? []);
    if (input.name && chosen.length) files.set(input.name, chosen);
  });
  return url && files.size ? { url, files } : null;
}

/**
 * Rimette i file nei campi allegato quando uniTicket rimanda indietro lo stesso modulo con degli errori.
 *
 * Il browser non riempie mai un campo file di una pagina nuova, quindi il modulo tornato con gli errori li ha persi
 * tutti, anche quelli che l'utente aveva scelto e il documento che l'assistente aveva allegato. Il widget li ha ancora:
 * li rimette, come se l'utente li avesse scelti di nuovo, solo nei campi vuoti e solo se la pagina è quella del modulo
 * mandato. Ritorna i campi riempiti.
 */
export function restoreFiles(sent: SentFiles, page: ParentNode, url: string): string[] {
  if (url !== sent.url || typeof DataTransfer === "undefined") return [];
  const restored: string[] = [];
  page.querySelectorAll<HTMLInputElement>('input[type="file"]').forEach((input) => {
    const chosen = sent.files.get(input.name);
    if (!chosen || input.disabled || input.files?.length) return;
    const transfer = new DataTransfer();
    chosen.forEach((file) => transfer.items.add(file));
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    restored.push(input.name);
  });
  return restored;
}
