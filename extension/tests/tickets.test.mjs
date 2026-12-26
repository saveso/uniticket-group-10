import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { takeQuestions } from "../src/questions.ts";
import { readTickets } from "../src/tickets.ts";

const ROOT = "https://uniticket.example/";
const parse = (html) => new JSDOM(html).window.document;
const DAY = "Sabato 26 Dicembre 2026 14:09";
const CLOSED = '<span class="badge bg-success">Chiusa</span> ';
const TAKEN = '<span class="badge bg-warning">Assegnata</span> <ul><li><b>Ufficio</b>: Piero Operatori</li></ul>';

// come la fa uniTicket (ticket_detail_table.html e user/ticket_detail.html), con dati finti
const ticketPage = (code, { status = TAKEN, closing = "", link = "" } = {}) => `
  <nav><a href="/messages/">Messaggi</a></nav>${link && `<a role="button" href="/tickets/${code}/messages/">${link}</a>`}
  <a href="/tickets/${code}/close/">Chiudi</a>
  <table class="ticket_detail"><tbody>
    <tr><th scope="row">Stato</th><td>${status}</td></tr>${closing}
    <tr><th scope="row">Creato da</th><td><b>Marta Greco</b> - ${DAY}
      <br><b>E-mail</b>: marta@example.it <br><b>Codice fiscale</b>: GRCMRT99A41D086X</td></tr>
    <tr><th scope="row">Competenza</th><td><ul><li><span class="badge bg-success">Competenza attiva</span>
      <b>(CLA) Pareri</b><br><small>- Assegnato a: Piero Operatori - ${DAY}</small></li></ul></td></tr>
    <tr><th scope="row">Tipo di richiesta</th><td>Parere</td></tr>
    <tr><th scope="row">Oggetto</th><td>Parere B2</td></tr>
    <tr><th scope="row">Descrizione</th><td><p>Prima riga<br>seconda</p><p>terza</p></td></tr>
    <tr><th scope="row"> Oggetto </th><td>quello del modulo</td></tr>
  </tbody></table>`;
const message = (who, body, after = "") => `<article class="it-card"><div class="it-card-body">
  <div class="category-top"><a class="category">${who}</a><span class="data"><svg></svg> ${DAY}</span></div>
  <h5 class="it-card-title">Re: Parere</h5><p class="it-card-text">${body}</p>${after}</div></article>`;

function site(pages) {
  const asked = [];
  const get = async (url, init) => {
    asked.push(`${init?.method ?? "GET"} ${String(url).replace(ROOT, "/")}`);
    const page = pages[String(url).replace(ROOT, "/")];
    return page === undefined ? new Response("", { status: 404 }) : new Response(page);
  };
  return { asked, read: (question) => readTickets(ROOT, question, get, parse) };
}

test("the list has the status and the messages to read, and no names of the staff", async () => {
  const row = (code, status) => ["1", `Oggetto ${code}`, code, "Parere", "26/12/2026 14:09", "Greco Marta", status];
  const title = '<svg class="icon icon-danger"><title>Rifiutata</title></svg><br><small>Piero Operatori</small>';
  const { asked, read } = site({
    "/user_all_tickets.json": JSON.stringify({
      recordsTotal: 31,
      data: [row("a1", CLOSED + title), row("b2", TAKEN), row("c3", '<span class="badge bg-danger">Open</span>')],
    }),
    "/messages/": `<table><tbody><tr><td><a href="/tickets/b2/">Oggetto</a></td><!-- <td></td> --><td>Parere</td>
      <td>${DAY}</td><td> 3 ( da leggere <span class="badge">1</span> )</td><td></td></tr></tbody></table>`,
  });
  const { count, tickets, note } = await read({});
  assert.equal(count, 31);
  assert.deepEqual(
    tickets.map(({ code, status, closing_status, messages, unread_from_office, url }) => [
      code, status, closing_status, messages, unread_from_office, url,
    ]),
    [
      ["a1", "chiuso", "Rifiutata", undefined, undefined, "/tickets/a1/"],
      ["b2", "in lavorazione", undefined, 3, 1, "/tickets/b2/"],
      ["c3", "in attesa di presa in carico", undefined, undefined, undefined, "/tickets/c3/"],
    ],
  );
  assert.match(note, /get_my_ticket/);
  assert.doesNotMatch(JSON.stringify(tickets), /Operatori|Greco/);
  assert.deepEqual((await read({ open_only: true })).tickets.map((ticket) => ticket.code), ["b2", "c3"]);
  assert.deepEqual([...new Set(asked)], ["POST /user_all_tickets.json", "GET /messages/"]);
});

test("a request comes with its messages, without the data of the user and of the staff", async () => {
  const text = '<p>Manca la <strong>data</strong>.</p><p>La scriva <a href="https://a.it/x">qui</a>.</p>';
  const attachment = '<p class="it-card-text"><a href="/tickets/a1/messages/1/download/attachment/">foglio.pdf</a></p>';
  const remove = '<button>Elimina il messaggio</button><div class="modal">Vuoi davvero eliminare?</div>';
  const { asked, read } = site({
    "/tickets/a1/": ticketPage("a1", {
      status: `${CLOSED}<span class="badge bg-danger">Rifiutata</span><br><small>Piero Operatori</small>`,
      closing: `<tr><th>Data chiusura</th><td>${DAY}</td></tr><tr><th>Motivazione chiusura</th><td><p>Scaduta</p></td></tr>`,
      link: "Messaggi",
    }),
    "/tickets/a1/messages/": message("Piero Operatori (Centro (CLA))", text, attachment) + message("Marta Greco (Utente)", "<p>Ecco</p>", remove),
  });
  const ticket = await read({ code: "a1" });
  assert.deepEqual(ticket, {
    code: "a1", subject: "Parere B2", category: "Parere", created: DAY, status: "chiuso", closing_status: "Rifiutata",
    closed: DAY, closing_reason: "Scaduta", description: "Prima riga\nseconda\nterza", offices: ["(CLA) Pareri"],
    url: "/tickets/a1/", messages_count: 2,
    messages: [
      { from: "ufficio", subject: "Re: Parere", text: "Manca la data.\nLa scriva qui (https://a.it/x).", date: DAY },
      { from: "utente", subject: "Re: Parere", text: "Ecco", date: DAY },
    ],
  });
  assert.deepEqual(asked, ["GET /tickets/a1/", "GET /tickets/a1/messages/"]);
});

test("new answers are not opened, because uniTicket would mark them as read", async () => {
  const { asked, read } = site({
    "/tickets/a1/": ticketPage("a1", { link: '<span class="badge bg-primary">Nuovi</span> Messaggi' }),
    "/tickets/a1/messages/": message("Piero (CLA)", "segreto"),
  });
  const ticket = await read({ code: "a1" });
  assert.equal(ticket.messages, undefined);
  assert.equal(ticket.messages_url, "/tickets/a1/messages/");
  assert.match(ticket.note, /non ha ancora letto/);
  assert.deepEqual(asked, ["GET /tickets/a1/"]);
});

test("only the page of a request is asked, whatever the code is", async () => {
  const { asked, read } = site({ "/tickets/a1/": ticketPage("a1") });
  for (const code of ["a1/close", "../api/ticket/close/a1", "a1%2Fclose", "a1?x", "a 1"])
    assert.equal((await read({ code })).status, 404);
  assert.deepEqual(asked, []);
  assert.equal((await read({ code: "altro" })).status, 404);
  // senza il link non ci sono messaggi
  assert.deepEqual((await read({ code: "a1" })).messages, []);
  assert.deepEqual(asked, ["GET /tickets/altro/", "GET /tickets/a1/"]);
});

test("a page that is not a request is an error, for example the login", async () => {
  const { read } = site({ "/tickets/a1/": "<h1>Accedi</h1>", "/user_all_tickets.json": "<h1>Accedi</h1>", "/messages/": "" });
  await assert.rejects(read({ code: "a1" }));
  await assert.rejects(read({}));
});

test("the questions of the agent leave the answer, however it is split", async () => {
  const event = (data) => `data: ${JSON.stringify(data)}\n\n`;
  const question = event({ type: "CUSTOM", name: "page_question", value: { id: "f", code: "a1" } });
  // chi scrive queste parole in chat non fa una domanda alla pagina
  const words = event({ type: "TEXT", delta: 'perché? {"type":"CUSTOM","name":"page_question"}' });
  const bytes = new TextEncoder().encode(event({ type: "RUN_STARTED" }) + question + words + event({ type: "END" }));
  for (const size of [1, 7, 1000]) {
    const asked = [];
    const parts = Array.from({ length: Math.ceil(bytes.length / size) }, (_, i) => bytes.slice(i * size, (i + 1) * size));
    const body = ReadableStream.from(parts).pipeThrough(takeQuestions((q) => asked.push(q)));
    assert.equal(await new Response(body).text(), event({ type: "RUN_STARTED" }) + words + event({ type: "END" }));
    assert.deepEqual(asked, [{ id: "f", code: "a1" }]);
  }
});
