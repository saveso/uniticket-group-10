import { test } from "node:test";
import assert from "node:assert/strict";
import { allowed } from "../src/messages.ts";
import { createBackend, THREAD_LIFE } from "../src/server.ts";

globalThis.location = { href: "https://uniticket.example/tickets/new/a/b/" };
const MARIO = { first_name: "Mario", last_name: "Rossi", email: "m@r.it" };

function setUp({
  saved = null,
  user = MARIO,
  form = { category_id: 7, fields: [] },
  catalog = [{ id: 7 }],
} = {}) {
  const state = { saved, sent: [], now: 1_000_000 };
  const request = createBackend({
    agent: async (message) => {
      state.sent.push(message);
      return new Response("data: {}\n\n", { headers: { "Content-Type": "text/event-stream" } });
    },
    form: () => form,
    catalog: async () => catalog,
    user: async () => user,
    loadThread: async () => state.saved,
    saveThread: async (thread) => {
      state.saved = thread;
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
  // la memoria qui non c'è: l'agente non deve proporla
  assert.deepEqual(sent.user.memory, { enabled: false, asked: true, values: {} });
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
  for (const path of ["/api/assistant/document/", "/api/assistant/memory/"])
    assert.equal((await request(path, { method: "POST" })).status, 501);
  assert.equal(state.sent.length, 1);
});

test("the service worker forwards only conversations", () => {
  assert.ok(allowed("/extension/conversation"));
  assert.ok(allowed("/extension/conversation/0b0e1f6e-1111-4222-8333-944455556666/messages"));
  for (const path of [
    "/conversation",
    "/extension/conversation/../health",
    "https://altrove.it/",
    "",
    null,
    {},
  ])
    assert.ok(!allowed(path), String(path));
});
