import { test } from "node:test";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { accountUrl, categoryId, markForm, readOpenForm, readUser } from "../src/page.ts";

const HTML = readFileSync(new URL("modulo.html", import.meta.url), "utf8");
const URL_NEW = "https://uniticket.example/tickets/new/servizi-didattici/prova/";
const open = (html = HTML, url = URL_NEW) => new JSDOM(html, { url }).window.document;

test("the open form is read like Django would describe it", () => {
  const form = readOpenForm(open());
  const field = Object.fromEntries(form.fields.map((item) => [item.id, item]));

  assert.equal(form.name, "Richiesta di prova");
  assert.equal(form.structure_name, "Servizi Didattici");
  assert.deepEqual(
    form.fields.map(({ id, type, required }) => [id, type, required]),
    [
      ["condizioni_field_id", "boolean", true],
      ["ticket_subject", "text", true],
      ["destinatario", "hidden", false],
      ["dal", "date", true],
      ["ora_dell'evento", "datetime", false],
      ["cellulare", "integer", true],
      ["email", "email", false],
      ["corso", "choice", true],
      ["sede", "choice", true],
      ["classi", "multiple_choice", true],
      ["esami", "array", true],
      ["allegato", "file", false],
    ],
  );
  assert.deepEqual(field.ticket_subject.constraints, { max_length: 255, min_length: 1 });
  assert.equal(field.ticket_subject.initial_value, "Richiesta di prova");
  assert.deepEqual(field.dal.constraints.input_formats, ["%d/%m/%Y", "%Y-%m-%d"]);
  assert.equal(field.cellulare.constraints.min_value, 0);
  // l'etichetta di un gruppo è la sua, non quella della prima opzione
  assert.equal(field.sede.label, "Sede");
  assert.deepEqual(field.sede.constraints.choices, [
    { value: "Interna", label: "Interna" },
    { value: "Esterna", label: "Esterna" },
  ]);
  assert.equal(field.sede.initial_value, "Esterna");
  // un'opzione ripetuta conta una volta, e il valore resta scritto come nella pagina
  assert.deepEqual(field.corso.constraints.choices, [
    { value: "", label: "Scegli una opzione" },
    { value: " Fisica", label: "Fisica" },
  ]);
  assert.deepEqual(field.classi.constraints.choices, [{ value: "IV", label: "classe IV" }]);
  assert.deepEqual(
    field.esami.fields.map(({ id, label }) => [id, label]),
    [["voto", "Voto"]],
  );
});

test("the CSRF token and the submit buttons never leave the page", () => {
  assert.doesNotMatch(
    JSON.stringify(readOpenForm(open())),
    /segreto|csrf|confirm_submit|compiled_by_user/,
  );
});

test("values already typed in the page are the ones sent", () => {
  const doc = open();
  doc.getElementById("id_cellulare").value = "333";
  doc.getElementById("id_classi_0").checked = true;
  doc.getElementById("id_esami-0-voto").value = "28";
  const field = Object.fromEntries(readOpenForm(doc).fields.map((item) => [item.id, item]));
  assert.equal(field.cellulare.initial_value, "333");
  assert.deepEqual(field.classi.initial_value, ["IV"]);
  assert.equal(field.esami.fields[0].initial_value, "28");
});

test("only the page of a new request has an open form", () => {
  assert.equal(readOpenForm(open(HTML, "https://uniticket.example/dashboard/")), null);
  assert.equal(readOpenForm(open("<nav></nav>")), null);
});

test("the same category always has the same positive number", () => {
  assert.equal(categoryId("ict", "vpn"), categoryId("ict", "vpn"));
  assert.notEqual(categoryId("ict", "vpn"), categoryId("ict", "wifi"));
  for (const slug of ["a", "b", "c", "à-è"]) {
    const id = categoryId("ict", slug);
    assert.ok(Number.isInteger(id) && id > 0 && id < 2 ** 31);
  }
});

test("the page is marked for the widget without touching the form", () => {
  for (const html of [HTML, HTML.replace('class="it-card-body"', 'id="gia-suo"')]) {
    const doc = open(html);
    markForm(doc);
    markForm(doc);
    const content = doc.getElementById("assistant-page-content");
    assert.ok(content.contains(doc.querySelector("form")));
    const markers = doc.querySelectorAll("[data-assistant-module]");
    assert.equal(markers.length, 1);
    assert.equal(markers[0].dataset.categoryId, String(categoryId("servizi-didattici", "prova")));
    assert.equal(doc.querySelector("form").getAttribute("action"), null);
  }
  const already = open(HTML.replace('class="it-card-body"', 'id="gia-suo"'));
  markForm(already);
  assert.ok(already.getElementById("gia-suo"));
});

test("the user comes from the account page", () => {
  const user = (more = "", code = "RSSMRA02B14D086U") =>
    readUser(
      open(`<table><tr><th>Nome</th><td>Mario</td></tr><tr><th>Cognome</th><td>Rossi</td></tr>
        <tr><th>E-mail</th><td>-</td></tr><tr><th>Codice fiscale</th><td>${code}</td></tr>${more}</table>`),
    );
  const row = (name, value) => `<tr><th scope="row">${name}</th><td>${value}</td></tr>`;
  const mario = { first_name: "Mario", last_name: "Rossi", email: "", taxpayer_id: "RSSMRA02B14D086U" };
  const none = { identifier: null, is_employee: false };

  assert.deepEqual(user(), { ...mario, ...none });
  assert.deepEqual(user("", "-"), { ...mario, ...none, taxpayer_id: "" });
  const [student, employee] = [row("utente", "231045"), row("Matricola Dipendente", "9012")];
  assert.deepEqual(user(student), { ...mario, identifier: 231045, is_employee: false });
  assert.deepEqual(user(employee + student), { ...mario, identifier: 9012, is_employee: true });
  // un altro numero nella tabella non è una matricola, e una matricola che non è un numero non serve
  assert.deepEqual(user(row("Telefono", "3471234567") + row("Matricola", "ND")), { ...mario, ...none });
});

test("without the account link the user is not logged in", () => {
  assert.equal(accountUrl(open()), "https://uniticket.example/account/");
  assert.equal(accountUrl(open("<nav></nav>")), null);
});
