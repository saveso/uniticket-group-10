import { test } from "node:test";
import assert from "node:assert/strict";
import { allowed } from "../src/messages.ts";
import { fileOf, MAX_FILE, toBase64 } from "../src/file.ts";
import { createBackend, THREAD_LIFE } from "../src/server.ts";

globalThis.location = { href: "https://uniticket.example/tickets/new/a/b/" };
const MARIO = { first_name: "Mario", last_name: "Rossi", email: "m@r.it" };

function setUp({
  saved = null,
  user = MARIO,
  form = { category_id: 7, fields: [] },
  catalog = [{ id: 7 }],
  tickets = async () => ({}),
  answer = () => new Response("data: {}\n\n", { headers: { "Content-Type": "text/event-stream" } }),
} = {}) {
  const state = { saved, sent: [], now: 1_000_000, memories: null };
  const request = createBackend({
    agent: async (message) => {
      state.sent.push(message);
      return answer();
    },
    form: () => form,
    catalog: async () => catalog,
    user: async () => user,
    tickets,
    loadThread: async () => state.saved,
    saveThread: async (thread) => {
      state.saved = thread;
    },
    memories: {
      load: async () => state.memories,
      save: async (memories) => {
        state.memories = memories;
      },
    },
    now: () => state.now,
  });
  return { state, request };
}
const current = async (request) =>
  (await (await request("/api/assistant/thread/current/")).json()).thread_id;

test("a message reaches the agent with the open form and the user", async () => {
  const { state, request } = setUp();
  const body = JSON.stringify({
    threadId: "t",
    messages: [{ content: "ciao" }],
    state: { category_id: 7 },
  });
  const response = await request("https://uniticket.example/api/assistant", {
    method: "POST",
    body,
  });

  assert.equal(await response.text(), "data: {}\n\n");
  assert.equal(state.sent[0].path, "/extension/conversation");
  const sent = JSON.parse(state.sent[0].body);
  assert.deepEqual(sent.form_schema, { category_id: 7, fields: [] });
  assert.deepEqual(sent.catalog, [{ id: 7 }]);
  assert.equal(sent.user.first_name, "Mario");
  // spenta e mai chiesta: l'agente può proporla
  assert.deepEqual(sent.user.memory, { enabled: false, asked: false, values: {} });
  assert.deepEqual(sent.messages, [{ content: "ciao" }]);
});

test("the conversation goes on after a reload, only for the same person and not forever", async () => {
  const { state, request } = setUp();
  assert.equal(await current(request), null);
  const id = (await (await request("/api/assistant/thread/new/", { method: "POST" })).json())
    .thread_id;
  assert.equal(await current(request), id);

  const other = setUp({
    saved: state.saved,
    user: { ...MARIO, first_name: "Anna", email: "a@r.it" },
  });
  assert.equal(await current(other.request), null);

  state.now += THREAD_LIFE;
  assert.equal(await current(request), null);
});

test("saved messages are asked to the agent, everything else is not there yet", async () => {
  const { state, request } = setUp();
  const id = "0b0e1f6e-1111-4222-8333-944455556666";
  await request(`/api/assistant/thread/${id}/messages/`);
  assert.equal(state.sent[0].path, `/extension/conversation/${id}/messages`);
  assert.equal((await request("/api/assistant/altro/")).status, 501);
  assert.equal(state.sent.length, 1);
});

test("the service worker forwards only conversations and documents", () => {
  assert.ok(allowed("/extension/document"));
  assert.ok(allowed(`/extension/answer/${"a".repeat(32)}`));
  assert.ok(allowed("/extension/conversation"));
  assert.ok(allowed("/extension/conversation/0b0e1f6e-1111-4222-8333-944455556666/messages"));
  for (const path of [
    "/conversation",
    "/extension/conversation/../health",
    "/extension/document/altro",
    "/extension/answer/",
    "https://altrove.it/",
    "",
    null,
    {},
  ])
    assert.ok(!allowed(path), String(path));
});

const attach = (request, file) => {
  const body = new FormData();
  body.append("file", file);
  return request("/api/assistant/document/", { method: "POST", body });
};

test("the agent reads a document, and its answer has the right status", async () => {
  // gli spazi arrivano mentre legge, lo stato vero solo alla fine
  const answers = [
    '  {"status": 200, "name": "a.pdf", "pages": 1, "text": "ciao", "ocr": false}',
    ' {"status": 422, "detail": "Non riesco a leggere questo PDF."}',
  ];
  const { state, request } = setUp({ answer: () => new Response(answers.shift()) });
  const file = new File([Uint8Array.from([0, 200, 255])], "a.pdf", { type: "application/pdf" });

  const read = await attach(request, file);
  assert.equal(read.status, 200);
  assert.deepEqual(await read.json(), { name: "a.pdf", pages: 1, text: "ciao", ocr: false });
  assert.equal(state.sent[0].path, "/extension/document");
  assert.deepEqual(JSON.parse(state.sent[0].body), { name: "a.pdf", content: "AMj/" });

  const refused = await attach(request, file);
  assert.equal(refused.status, 422);
  assert.deepEqual(await refused.json(), { detail: "Non riesco a leggere questo PDF." });
});

test("a file that is too big does not leave the page", async () => {
  const { state, request } = setUp();
  const refused = await attach(request, new File([new Uint8Array(MAX_FILE + 1)], "a.pdf"));
  assert.equal(refused.status, 413);
  assert.deepEqual(state.sent, []);
});

test("the file of a document comes back only to its owner and its conversation", async () => {
  const bytes = Uint8Array.from({ length: 100_000 }, (_, i) => i % 256);
  const content = await toBase64(new Blob([bytes]));
  const saved = { owner: "mario", thread: "t", name: "a.png", type: "image/png", content };

  const file = fileOf(saved, "mario", "t");
  assert.deepEqual([file.name, file.type], ["a.png", "image/png"]);
  assert.deepEqual(new Uint8Array(await file.arrayBuffer()), bytes);
  assert.equal(fileOf(saved, "anna", "t"), null);
  assert.equal(fileOf(saved, "mario", "altra"), null);
  assert.equal(fileOf(saved, "mario", undefined), null);
  assert.equal(fileOf(null, "mario", "t"), null);
});

test("a question of the agent gets its answer from the page, also when the page cannot read", async () => {
  const id = "a".repeat(32);
  const event = `data: ${JSON.stringify({ type: "CUSTOM", name: "page_question", value: { id, code: "x1" } })}\n\n`;
  const send = (request) =>
    request("/api/assistant", { method: "POST", body: JSON.stringify({ threadId: "t" }) });

  const asked = [];
  const tickets = async (question) => asked.push(question) && { status: "chiuso" };
  const works = setUp({ tickets, answer: () => new Response(`${event}data: fine\n\n`) });
  assert.equal(await (await send(works.request)).text(), "data: fine\n\n");
  await new Promise((done) => setTimeout(done));
  assert.deepEqual(asked, [{ code: "x1" }]);
  assert.deepEqual(works.state.sent[1], {
    path: `/extension/answer/${id}`,
    method: "POST",
    body: '{"status":"chiuso"}',
  });

  const broken = setUp({ tickets: () => Promise.reject(new Error("x")), answer: () => new Response(event) });
  await (await send(broken.request)).text();
  await new Promise((done) => setTimeout(done));
  assert.match(JSON.parse(broken.state.sent[1].body).error, /Dashboard/);
});

test("who is not recognised gets answers, but nothing is saved or shown again", async () => {
  // la pagina dell'utente è arrivata senza i suoi dati, per esempio quella di accesso
  const nobody = { first_name: "", last_name: "", email: "" };
  const ada = setUp();
  await ada.request("/api/assistant/thread/new/", { method: "POST" });
  const { saved } = ada.state;
  const { state, request } = setUp({ saved, user: nobody });
  const memory = (init) => request("/api/assistant/memory/", init);

  assert.equal(await current(request), null);
  const id = (await (await request("/api/assistant/thread/new/", { method: "POST" })).json()).thread_id;
  const body = JSON.stringify({ threadId: id, messages: [] });
  assert.equal((await request("/api/assistant", { method: "POST", body })).status, 200);
  // la domanda sulla memoria non si fa: non si potrebbe salvare la risposta
  assert.deepEqual(JSON.parse(state.sent[0].body).user.memory, { enabled: false, asked: true, values: {} });
  assert.equal((await memory({ method: "POST", body: '{"enabled": true}' })).status, 503);
  assert.deepEqual(await (await memory()).json(), { enabled: false, asked: true, values: [] });
  assert.equal(state.memories, null);
  assert.equal(await current(request), null);
  // la conversazione salvata di un'altra persona resta sua
  assert.deepEqual(state.saved, saved);
});
