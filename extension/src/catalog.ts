import { categoryId, text } from "./page";

/** Una tipologia di richiesta come la vuole l'agente (agent/app/client/api.py). */
export interface Category {
  id: number;
  name: string;
  description: string | null;
  structure_id: number;
  structure_name: string;
  url: string;
}

export interface SavedCatalog {
  owner: string;
  readAt: number;
  categories: Category[];
}

export const CATALOG_LIFE = 24 * 60 * 60 * 1000;
// Quante pagine si chiedono insieme a uniTicket: poche, è il sito di tutti.
const TOGETHER = 4;
const API = "api/ticket/category/list/";
const MAX_PAGES = 50;

/** Fa una cosa per ogni elemento, poche alla volta, tenendo l'ordine. */
async function each<T, R>(items: T[], work: (item: T) => Promise<R>): Promise<R[]> {
  const results: R[] = [];
  let next = 0;
  const worker = async () => {
    while (next < items.length) {
      const i = next++;
      results[i] = await work(items[i]);
    }
  };
  await Promise.all(Array.from({ length: TOGETHER }, worker));
  return results;
}

const options = (doc: Document, id: string) =>
  Array.from(doc.querySelectorAll<HTMLOptionElement>(`#${id} option`))
    .filter((option) => option.value)
    .map((option) => ({ slug: option.value, name: text(option) }));

interface ApiCategory {
  organizational_structure: string;
  slug: string;
  name: string;
  description?: string | null;
  allow_anonymous?: boolean;
  is_hidden?: boolean;
  date_start?: string | null;
  date_end?: string | null;
}

/**
 * Le tipologie dalle API originali di uniTicket, che hanno anche le descrizioni. Le API si possono spegnere: senza, il
 * catalogo ha solo i nomi.
 */
async function readApi(get: typeof fetch, root: string): Promise<ApiCategory[]> {
  const found: ApiCategory[] = [];
  try {
    for (let page = 1; page <= MAX_PAGES; page++) {
      const response = await get(`${root}${API}?page=${page}`);
      if (!response.ok) break;
      const { results, next } = await response.json();
      found.push(...results);
      if (!next) break;
    }
  } catch {
    // risposta che non è quella delle API: si va avanti con quello che c'è
  }
  return found;
}

/** Una richiesta aperta a tutti, anche a chi non è entrato: uniTicket la lascia aprire ma non la mette negli elenchi. */
const openToAll = (item: ApiCategory, now: number) =>
  item.allow_anonymous === true &&
  !item.is_hidden &&
  !(item.date_start && Date.parse(item.date_start) > now) &&
  !(item.date_end && Date.parse(item.date_end) <= now);

/**
 * Il catalogo delle richieste che l'utente può aprire, dalle pagine con cui uniTicket gliele fa scegliere: una per
 * struttura. Così i permessi li decide uniTicket, e funziona anche con le API spente.
 */
export async function readCatalog(
  newTicket: string,
  get: typeof fetch,
  parse: (html: string) => Document,
): Promise<{ categories: Category[]; complete: boolean }> {
  const page = async (url: string) => {
    const response = await get(url);
    if (!response.ok) throw new Error(`Catalogo non disponibile: ${response.status}`);
    return parse(await response.text());
  };
  const base = new URL(newTicket);
  const root = new URL("../../", base).href;
  const structures = options(await page(base.href), "structure_slug");
  // la pagina di una struttura può non rispondere: le altre servono lo stesso, ma il catalogo non è completo
  let complete = structures.length > 0;
  const [fromApi, lists] = await Promise.all([
    readApi(get, root),
    each(structures, async ({ slug }) => {
      try {
        return options(
          await page(new URL(`${encodeURIComponent(slug)}/`, base).href),
          "category_slug",
        );
      } catch {
        complete = false;
        return [];
      }
    }),
  ]);
  const now = Date.now();
  const categories = structures.flatMap((structure, i) => {
    const known = fromApi.filter((item) => item.organizational_structure === structure.slug);
    const listed = new Set(lists[i].map((category) => category.slug));
    const others = known.filter((item) => !listed.has(item.slug) && openToAll(item, now));
    return [...lists[i], ...others].map(({ slug, name }) => ({
      id: categoryId(structure.slug, slug),
      name,
      description: known.find((item) => item.slug === slug)?.description || null,
      structure_id: categoryId(structure.slug),
      structure_name: structure.name,
      url: new URL(`${encodeURIComponent(structure.slug)}/${encodeURIComponent(slug)}/`, base)
        .pathname,
    }));
  });
  return { categories, complete };
}
