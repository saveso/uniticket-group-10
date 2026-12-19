/** Uno script o un foglio di stile esterno di una pagina. */
export interface PageAsset {
  kind: "script" | "style";
  url: string;
}

const ASSET =
  /<script\b[^>]*?\bsrc\s*=\s*(["'])(.*?)\1[^>]*>|<link\b(?=[^>]*\brel\s*=\s*["']?stylesheet)[^>]*?\bhref\s*=\s*(["'])(.*?)\3[^>]*>/gi;

/** Gli script e i fogli di stile esterni di una pagina, nell'ordine in cui la pagina li carica, senza doppioni. */
export function pageAssets(html: string, base: string): PageAsset[] {
  const assets: PageAsset[] = [];
  const seen = new Set<string>();
  for (const match of html.matchAll(ASSET)) {
    const kind = match[2] !== undefined ? "script" : "style";
    const raw = (match[2] ?? match[4] ?? "").replaceAll("&amp;", "&");
    let url: string;
    try {
      url = new URL(raw, base).href;
    } catch {
      continue;
    }
    if (!raw || seen.has(url)) continue;
    seen.add(url);
    assets.push({ kind, url });
  }
  return assets;
}

type AssetDocument = Pick<
  Document,
  "baseURI" | "scripts" | "createElement" | "head" | "querySelectorAll"
>;

function load(element: HTMLScriptElement | HTMLLinkElement, doc: AssetDocument, timeout: number) {
  return new Promise<void>((resolve) => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const done = () => {
      clearTimeout(timer);
      resolve();
    };
    element.addEventListener("load", done, { once: true });
    element.addEventListener("error", done, { once: true });
    timer = setTimeout(done, timeout);
    doc.head.appendChild(element);
  });
}

/**
 * Carica gli script e i fogli di stile di una pagina che la pagina aperta non ha, uno dopo l'altro.
 *
 * Quando l'assistente apre un modulo, HTMX prende dalla pagina del modulo solo il suo contenuto: restano fuori gli
 * script e gli stili che Django mette in fondo per i campi del modulo (il calendario dei campi data e ora, le righe
 * delle tabelle, i campi di testo che crescono). Questi li carica qui, una volta sola, come farebbe la pagina intera.
 * Ritorna gli indirizzi caricati.
 */
export async function loadMissingAssets(
  html: string,
  doc: AssetDocument = document,
  timeout = 10000,
): Promise<string[]> {
  const scripts = new Set(Array.from(doc.scripts, (script) => script.src).filter(Boolean));
  const styles = new Set(
    Array.from(
      doc.querySelectorAll<HTMLLinkElement>('link[rel="stylesheet"]'),
      (link) => link.href,
    ),
  );
  const loaded: string[] = [];
  for (const asset of pageAssets(html, doc.baseURI)) {
    if (asset.kind === "script") {
      if (scripts.has(asset.url)) continue;
      const script = doc.createElement("script");
      script.src = asset.url;
      script.async = false;
      await load(script, doc, timeout);
      scripts.add(asset.url);
    } else {
      if (styles.has(asset.url)) continue;
      const link = doc.createElement("link");
      link.rel = "stylesheet";
      link.href = asset.url;
      void load(link, doc, timeout);
      styles.add(asset.url);
    }
    loaded.push(asset.url);
  }
  return loaded;
}

export interface DatePickerOptions {
  format: string;
  locale: string;
  showTodayButton: boolean;
}

/** Le opzioni con cui la pagina prepara i calendari dei campi data e ora, lette dal suo script. */
export function datePickerOptions(html: string, language = "it"): DatePickerOptions {
  const call = /\.datetimepicker\(\s*\{([\s\S]*?)\}\s*\)/.exec(html)?.[1] ?? "";
  const read = (name: string) => new RegExp(`\\b${name}\\s*:\\s*["']([^"']+)["']`).exec(call)?.[1];
  return {
    format: read("format") ?? "DD/MM/yyyy HH:mm",
    locale: read("locale") ?? language,
    showTodayButton: !/\bshowTodayButton\s*:\s*false\b/.test(call),
  };
}

interface DatePickerQuery {
  data(key: string): unknown;
  datetimepicker(options: DatePickerOptions): unknown;
}
export type DatePickerJQuery = ((elements: Element | Element[]) => DatePickerQuery) & {
  fn: { datetimepicker?: unknown };
};

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Prepara il calendario dei campi data e ora che non ce l'hanno.
 *
 * Con la pagina intera lo prepara lo script di uniTicket. Con HTMX quello script o non arriva (modulo aperto
 * dall'assistente) o parte prima del plugin del calendario (pagina aperta navigando): qui si aspetta il plugin, fino
 * a `wait` millisecondi, e si preparano i campi con le opzioni della pagina. Ritorna quanti campi ha preparato.
 */
export async function setUpDatePickers(
  page: ParentNode,
  options: DatePickerOptions,
  jquery: DatePickerJQuery | undefined = (globalThis as { jQuery?: DatePickerJQuery }).jQuery,
  wait = 5000,
): Promise<number> {
  if (!jquery) return 0;
  const fields = Array.from(page.querySelectorAll(".uniticket-datetimepicker")).filter(
    (field) => !jquery(field).data("DateTimePicker"),
  );
  if (!fields.length) return 0;
  for (let waited = 0; typeof jquery.fn.datetimepicker !== "function"; waited += 100) {
    if (waited >= wait) return 0;
    await sleep(100);
  }
  jquery(fields).datetimepicker(options);
  return fields.length;
}
