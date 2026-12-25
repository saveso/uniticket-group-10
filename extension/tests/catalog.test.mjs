import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { readCatalog } from "../src/catalog.ts";
import { categoryId } from "../src/page.ts";

const NEW = "https://uniticket.example/base/tickets/new/";
const select = (id, options) =>
  `<select id="${id}"><option value=""></option>${options.map(([slug, name]) => `<option value="${slug}">${name}</option>`).join("")}</select>`;
const STRUCTURES = select("structure_slug", [
  ["ict", "Area ICT"],
  ["museo", "Sistema Museale"],
]);
const item = (structure, slug, more = {}) => ({
  organizational_structure: structure,
  slug,
  name: `API ${slug}`,
  description: `descrizione di ${slug}`,
  ...more,
});
const PAGES = {
  [NEW]: STRUCTURES,
  [`${NEW}ict/`]:
    STRUCTURES +
    select("category_slug", [
      ["vpn", " Richiesta \n VPN "],
      ["wifi", "Wi-Fi"],
    ]),
  [`${NEW}museo/`]: STRUCTURES,
  "https://uniticket.example/base/api/ticket/category/list/?page=1": {
    results: [item("ict", "vpn"), item("ict", "solo-dipendenti", { allow_employee: true })],
    next: "sì",
  },
  "https://uniticket.example/base/api/ticket/category/list/?page=2": {
    results: [
      item("museo", "visita", { allow_anonymous: true }),
      item("museo", "nascosta", { allow_anonymous: true, is_hidden: true }),
      item("museo", "scaduta", { allow_anonymous: true, date_end: "2020-01-01T00:00:00+01:00" }),
      item("museo", "futura", { allow_anonymous: true, date_start: "2999-01-01T00:00:00+01:00" }),
    ],
    next: null,
  },
};
const parse = (html) => new JSDOM(html).window.document;
const site = (pages) => async (url) => {
  const page = pages[String(url)];
  if (page === undefined) return new Response("", { status: 404 });
  return new Response(typeof page === "string" ? page : JSON.stringify(page));
};
const without = (match) =>
  Object.fromEntries(Object.entries(PAGES).filter(([url]) => !match.test(url)));

test("the catalogue has what uniTicket lets the user choose, with the descriptions of the API", async () => {
  const { categories, complete } = await readCatalog(NEW, site(PAGES), parse);

  assert.ok(complete);
  assert.deepEqual(categories[0], {
    // lo stesso numero che avrà il modulo una volta aperto
    id: categoryId("ict", "vpn"),
    name: "Richiesta VPN",
    description: "descrizione di vpn",
    structure_id: categoryId("ict"),
    structure_name: "Area ICT",
    url: "/base/tickets/new/ict/vpn/",
  });
  // "solo-dipendenti" non è negli elenchi dell'utente; "visita" è aperta a tutti e uniTicket non la elenca
  assert.deepEqual(
    categories.map((category) => category.url.split("/").at(-2)),
    ["vpn", "wifi", "visita"],
  );
});

test("without the API there are still the names", async () => {
  for (const pages of [
    without(/\/api\//),
    { ...PAGES, "https://uniticket.example/base/api/ticket/category/list/?page=1": "<html>" },
  ]) {
    const { categories, complete } = await readCatalog(NEW, site(pages), parse);
    assert.ok(complete);
    assert.deepEqual(
      categories.map(({ name, description }) => [name, description]),
      [
        ["Richiesta VPN", null],
        ["Wi-Fi", null],
      ],
    );
  }
});

test("a structure that does not answer is skipped, and the catalogue is not complete", async () => {
  const { categories, complete } = await readCatalog(NEW, site(without(/museo\/$/)), parse);
  assert.equal(complete, false);
  assert.ok(categories.some((category) => category.name === "Wi-Fi"));
  await assert.rejects(readCatalog(NEW, site({}), parse));
});
