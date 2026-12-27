import { test } from "node:test";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";

const HTML = readFileSync(new URL("modulo.html", import.meta.url), "utf8");
const DOM_CLASSES = ["Document", "Event", "HTMLInputElement", "HTMLSelectElement", "HTMLTextAreaElement"];

/** La pagina con il modulo; `script` fa quello che fa formset_js.js di uniTicket quando si aggiunge una riga. */
function open({ script = true } = {}) {
  const { window } = new JSDOM(HTML, { url: "https://uniticket.example/tickets/new/a/b/" });
  for (const name of DOM_CLASSES) globalThis[name] = window[name];
  const form = window.document.querySelector("form");
  const sent = [];
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    sent.push("inviato");
  });
  const total = window.document.getElementById("id_esami-TOTAL_FORMS");
  if (script)
    window.document.addEventListener("click", (event) => {
      if (!event.target.matches(".add-form-row")) return;
      const row = window.document.createElement("div");
      const template = window.document.getElementById("formset-template-esami").innerHTML;
      row.innerHTML = template.replaceAll("esami-NNNNN", `esami-${total.value}`);
      event.target.parentElement.before(row);
      total.value = String(Number(total.value) + 1);
    });
  return { form, sent, total, cell: (row) => form.querySelector(`[name="esami-${row}-voto"]`) };
}

const { applyFieldValue } = await (open(), import("../../widget/src/components/tools/set-field.tsx"));
const { MAX_ROWS, withCurrentRows } = await import("../../widget/src/django/table-rows.ts");

test("a value for a row that is not there opens it with the button of the page", () => {
  const { form, sent, total, cell } = open();

  assert.equal(applyFieldValue("esami-0-voto", "28", form), true);
  assert.equal(total.value, "1");
  assert.equal(applyFieldValue("esami-2-voto", "30", form), true);
  assert.deepEqual([total.value, cell(0).value, cell(1).value, cell(2).value], ["3", "28", "", "30"]);
  assert.deepEqual(sent, []);
});

test("the button never sends the request, not even if the script of the page is missing", () => {
  const { form, sent, total } = open({ script: false });
  // senza il blocco, in questa pagina premere il pulsante manda il modulo
  form.querySelector(".add-form-row").click();
  assert.deepEqual(sent, ["inviato"]);

  assert.equal(applyFieldValue("esami-1-voto", "30", form), false);
  assert.deepEqual([sent.length, total.value], [1, "1"]);
});

test("no row is opened for a cell that cannot be there", () => {
  const { form, total } = open();

  for (const name of [`esami-${MAX_ROWS}-voto`, "esami-NNNNN-altro", "viaggi-1-voto"])
    assert.equal(applyFieldValue(name, "30", form), false);
  assert.equal(total.value, "1");
});

test("the rows sent to the agent are the ones on the page", () => {
  const { form, cell } = open();
  applyFieldValue("esami-0-voto", "28", form);
  applyFieldValue("esami-1-voto", "30", form);
  const known = { cellulare: "333", "esami-0-voto": "28", "esami-1-voto": "30" };
  assert.deepEqual(withCurrentRows(known, form), known);

  // "Rimuovi inserimento" non manda nessun evento
  cell(1).closest("div").remove();
  assert.deepEqual(withCurrentRows(known, form), { cellulare: "333", "esami-0-voto": "28" });
  assert.deepEqual(withCurrentRows(known, null), known);
});
