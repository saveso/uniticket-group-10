import { test } from "node:test";
import assert from "node:assert/strict";
import { readSavedMessages, startThread, threadHistory } from "../src/django/thread.ts";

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

test("only well formed saved messages are shown again, with the agent's ids", async () => {
  assert.deepEqual(
    readSavedMessages({
      messages: [
        { id: "u1", role: "user", text: "Vorrei il certificato" },
        { id: "s1", role: "system", text: "istruzioni" },
        { role: "assistant", text: "senza id" },
        { id: "a1", role: "assistant", text: "Ciao Mario!" },
      ],
    }),
    [
      { id: "u1", role: "user", text: "Vorrei il certificato" },
      { id: "a1", role: "assistant", text: "Ciao Mario!" },
    ],
  );
  assert.deepEqual(readSavedMessages({ altro: 1 }), []);

  const { request, calls } = fakeFetch({
    "GET /api/assistant/thread/t-1/messages/": [
      200,
      {
        messages: [
          { id: "u1", role: "user", text: "Vorrei il certificato" },
          { id: "a1", role: "assistant", text: "Ciao Mario!" },
        ],
      },
    ],
  });
  const repository = await threadHistory(request, "t-1").load();
  assert.deepEqual(calls, ["GET /api/assistant/thread/t-1/messages/"]);
  assert.deepEqual(
    repository.messages.map(({ message }) => [message.id, message.role, message.content[0].text]),
    [
      ["u1", "user", "Vorrei il certificato"],
      ["a1", "assistant", "Ciao Mario!"],
    ],
  );

  // se la lettura non riesce la conversazione riparte vuota
  const failing = fakeFetch({});
  assert.deepEqual((await threadHistory(failing.request, "t-2").load()).messages, []);
});
