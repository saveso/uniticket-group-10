import { test } from "node:test";
import assert from "node:assert/strict";
import {
  isRestored,
  readSavedMessages,
  restoredResult,
  startThread,
  threadHistory,
} from "../src/django/thread.ts";

function fakeFetch(routes) {
  const calls = [];
  const request = async (url, init = {}) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    const answer = routes[`${init.method ?? "GET"} ${url}`];
    if (answer instanceof Error) throw answer;
    const [status, body] = answer ?? [404, {}];
    return { ok: status >= 200 && status < 300, status, json: async () => body };
  };
  return { request, calls };
}

test("the widget resumes the last recent conversation, or opens a new one", async () => {
  const resumed = fakeFetch({
    "GET /api/assistant/thread/current/": [200, { thread_id: "t-old" }],
  });
  assert.equal(await startThread(resumed.request), "t-old");
  assert.deepEqual(resumed.calls, ["GET /api/assistant/thread/current/"]);

  const fresh = fakeFetch({ "POST /api/assistant/thread/new/": [201, { thread_id: "t-new" }] });
  assert.equal(await startThread(fresh.request), "t-new");
  assert.deepEqual(fresh.calls, [
    "GET /api/assistant/thread/current/",
    "POST /api/assistant/thread/new/",
  ]);

  // se Django non risponde alla prima domanda, si apre comunque una conversazione nuova
  const offline = fakeFetch({
    "GET /api/assistant/thread/current/": new Error("offline"),
    "POST /api/assistant/thread/new/": [201, { thread_id: "t-new" }],
  });
  assert.equal(await startThread(offline.request), "t-new");
});

test("saved turns come back with their cards, marked so that they do not touch the page", async () => {
  const tickets =
    '{"tickets": [{"category_id": 3, "title": "Certificato", "structure_name": "DiSU", "url": "/t/3/"}]}';
  const saved = {
    messages: [
      { id: "u1", role: "user", text: "Vorrei il certificato" },
      {
        id: "a1",
        role: "assistant",
        parts: [
          { type: "tool", id: "c0", name: "find_ticket_categories", result: "true" },
          { type: "tool", id: "c1", name: "suggest_tickets", result: tickets },
          { type: "text", text: "Ecco il modulo." },
          { type: "tool", id: "c2", name: "set_field", result: { non: "stringa" } },
        ],
      },
      { id: "s1", role: "system", text: "istruzioni" },
      { role: "assistant", parts: [{ type: "text", text: "senza id" }] },
      { id: "a2", role: "assistant", parts: [{ type: "altro" }] },
    ],
  };
  assert.deepEqual(readSavedMessages(saved), [
    { id: "u1", role: "user", text: "Vorrei il certificato" },
    {
      id: "a1",
      role: "assistant",
      parts: [
        { type: "tool", id: "c0", name: "find_ticket_categories", result: "true" },
        { type: "tool", id: "c1", name: "suggest_tickets", result: tickets },
        { type: "text", text: "Ecco il modulo." },
      ],
    },
  ]);
  assert.deepEqual(readSavedMessages({ altro: 1 }), []);

  const { request, calls } = fakeFetch({ "GET /api/assistant/thread/t-1/messages/": [200, saved] });
  const repository = await threadHistory(request, "t-1").load();
  assert.deepEqual(calls, ["GET /api/assistant/thread/t-1/messages/"]);
  const [user, assistant] = repository.messages.map(({ message }) => message);
  assert.equal(user.id, "u1");
  assert.equal(assistant.id, "a1");
  assert.deepEqual(
    assistant.content.map((part) => [part.type, part.toolName ?? part.text]),
    [
      ["tool-call", "find_ticket_categories"],
      ["tool-call", "suggest_tickets"],
      ["text", "Ecco il modulo."],
    ],
  );
  const cards = assistant.content.find((part) => part.toolName === "suggest_tickets");
  assert.equal(cards.result.restored, true);
  assert.equal(cards.result.tickets[0].url, "/t/3/");

  // se la lettura non riesce la conversazione riparte vuota
  const failing = fakeFetch({});
  assert.deepEqual((await threadHistory(failing.request, "t-2").load()).messages, []);
});

test("a restored result is marked, and only a restored one", () => {
  assert.equal(
    isRestored(restoredResult('{"ok": true, "field_id": "nome", "value": "Mario"}')),
    true,
  );
  assert.equal(restoredResult("true"), true);
  assert.equal(isRestored(restoredResult("true")), false);
  assert.equal(isRestored('{"ok": true}'), false);
  assert.equal(isRestored({ ok: true }), false);
});
