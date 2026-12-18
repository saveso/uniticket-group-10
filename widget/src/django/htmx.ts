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

// Gli attributi in cui Bootstrap salva lo stile del body da rimettere quando chiude una finestra modale.
const SAVED_STYLES: Array<[string, string]> = [
  ["data-bs-overflow", "overflow"],
  ["data-bs-padding-right", "padding-right"],
];

/**
 * Toglie il blocco dello scroll lasciato da una finestra modale di Bootstrap che non si è chiusa.
 *
 * La conferma dell'invio di un modulo è una finestra modale: mentre è aperta Bootstrap mette `modal-open` e
 * `overflow: hidden` sul body. Con hx-boost l'invio sostituisce il contenuto del body, finestra compresa, ma non il
 * body: senza questo la pagina dopo resta senza scroll. Rimette lo stile come fa Bootstrap quando chiude la finestra;
 * non fa niente se il body non è bloccato o se una finestra è ancora aperta.
 */
export function releaseModalLock(doc: Document = document): void {
  const body = doc.body;
  if (!body.classList.contains("modal-open") || doc.querySelector(".modal.show")) return;
  doc.querySelectorAll(".modal-backdrop").forEach((backdrop) => backdrop.remove());
  body.classList.remove("modal-open");
  for (const [attribute, property] of SAVED_STYLES) {
    const before = body.getAttribute(attribute);
    if (before === null) {
      body.style.removeProperty(property);
    } else {
      body.removeAttribute(attribute);
      body.style.setProperty(property, before);
    }
  }
}
