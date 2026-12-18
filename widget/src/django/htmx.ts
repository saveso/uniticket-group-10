interface SwapApi {
  selectAndSwap(
    style: string,
    target: Element,
    source: Element,
    response: string,
    settleInfo: unknown,
  ): void;
}
interface Htmx {
  process(element: Element): void;
  defineExtension(
    name: string,
    extension: {
      init(api: SwapApi): void;
      handleSwap(
        style: string,
        target: Element,
        fragment: DocumentFragment,
        settleInfo: unknown,
      ): ChildNode[] | false;
    },
  ): void;
}
declare global {
  interface Window {
    htmx?: Htmx;
  }
}
const registered = new WeakSet<Htmx>();
export function registerTicketSwap() {
  const htmx = window.htmx;
  if (!htmx || registered.has(htmx)) return;
  let api: SwapApi;
  htmx.defineExtension("ticket-form", {
    init(value) {
      api = value;
    },
    handleSwap(style, target, fragment, settleInfo) {
      if (style !== "ticket-form" || target.id !== "assistant-page-content") return false;
      // HTMX's delete swap also cleans up fields whose IDs contain apostrophes.
      Array.from(target.children).forEach((child) =>
        api.selectAndSwap("delete", child, child, "", settleInfo),
      );
      const children = Array.from(fragment.childNodes);
      target.replaceChildren(fragment);
      return children;
    },
  });
  registered.add(htmx);
}

// Gli stili che Bootstrap mette sul body mentre una finestra modale è aperta, con gli attributi in cui salva quelli di prima.
const LOCK_STYLES: Array<[string, string]> = [
  ["overflow", "data-bs-overflow"],
  ["padding-right", "data-bs-padding-right"],
];

/**
 * Toglie il blocco dello scroll lasciato da una finestra modale di Bootstrap che non c'è più.
 *
 * La conferma dell'invio di un modulo è una finestra modale: mentre è aperta Bootstrap mette `modal-open` e
 * `overflow: hidden` sul body. Con hx-boost l'invio sostituisce il contenuto del body, finestra compresa, ma non il
 * body: senza questo la pagina dopo resta senza scroll. Se nessuna finestra è aperta toglie classe, stili e sfondi,
 * senza rimettere lo stile che Bootstrap aveva salvato: con Bootstrap caricato due volte lo stile "di prima" salvato
 * dalla seconda copia è già il blocco. Non fa niente se una finestra è ancora aperta o se la pagina non è bloccata.
 */
export function releaseModalLock(doc: Document = document): void {
  const body = doc.body;
  if (doc.querySelector(".modal.show")) return;
  const backdrops = doc.querySelectorAll(".modal-backdrop");
  const locked =
    body.classList.contains("modal-open") ||
    backdrops.length > 0 ||
    body.style.getPropertyValue("overflow") === "hidden" ||
    LOCK_STYLES.some(([, attribute]) => body.getAttribute(attribute) !== null);
  if (!locked) return;
  backdrops.forEach((backdrop) => backdrop.remove());
  body.classList.remove("modal-open");
  for (const [property, attribute] of LOCK_STYLES) {
    body.style.removeProperty(property);
    body.removeAttribute(attribute);
  }
}

const EXTERNAL_SCRIPT = /<script\b[^>]*?\bsrc\s*=\s*(["'])(.*?)\1[^>]*>\s*<\/script\s*>/gi;

// Gli script esterni che la pagina ha caricato. Restano caricati anche quando HTMX toglie il loro tag dal body,
// quindi non basta guardare quelli che la pagina ha adesso.
const loadedScripts = new Set<string>();

/**
 * Toglie da una pagina che arriva con HTMX gli script esterni che la pagina ha già caricato.
 *
 * Con hx-boost HTMX rimette nel body la pagina nuova e ne esegue gli script: senza questo, a ogni pagina Bootstrap
 * Italia si carica un'altra volta e ogni suo comando scatta una volta per copia (due sfondi per una finestra, lo
 * scroll salvato già bloccato). Una libreria già caricata non serve rilanciarla: le sue parti si preparano al primo
 * caricamento e poi ascoltano tutta la pagina. Gli script scritti nella pagina e quelli nuovi restano.
 */
export function dropLoadedScripts(
  html: string,
  doc: Pick<Document, "scripts" | "baseURI"> = document,
  loaded: Set<string> = loadedScripts,
): string {
  Array.from(doc.scripts, (script) => script.src)
    .filter(Boolean)
    .forEach((src) => loaded.add(src));
  if (!loaded.size) return html;
  return html.replace(EXTERNAL_SCRIPT, (tag, _quote: string, src: string) => {
    try {
      return loaded.has(new URL(src.replaceAll("&amp;", "&"), doc.baseURI).href) ? "" : tag;
    } catch {
      return tag;
    }
  });
}
