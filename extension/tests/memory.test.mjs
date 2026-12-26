import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createMemory, KEYS, RETENTION } from "../src/memory.ts";
import { memoryApi } from "../../widget/src/django/memory.ts";

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

/** Il widget vero sopra la memoria del browser: le richieste sono quelle che farebbe a Django. */
function setUp(owner = "mario") {
  const state = { memories: null, owner, now: 1_000_000 };
  const storage = {
    load: async () => structuredClone(state.memories),
    save: async (memories) => {
      state.memories = structuredClone(memories);
    },
  };
  const memory = createMemory(storage, async () => state.owner, () => state.now);
  const api = memoryApi(async (url, init = {}) => {
    const path = String(url).replace("/api/assistant/memory/", "");
    const { status, body } = await memory.answer(path, init.method ?? "GET", init.body ?? "");
    return new Response(JSON.stringify(body), { status });
  });
  return { state, memory, api };
}

test("the data are the same ones of Django and of the agent", () => {
  const django = /KEYS = \{(.*?)\n\}/s.exec(read("uniticket/extensions/assistant/memory.py"))[1];
  const labels = Object.fromEntries([...django.matchAll(/"(\w+)": "([^"]+)"/g)].map(([, key, label]) => [key, label]));
  assert.deepEqual(KEYS, labels);
  const agent = /MEMORY_KEYS = \((.*?)\)/s.exec(read("agent/app/forms/memory.py"))[1];
  assert.deepEqual([...agent.matchAll(/"(\w+)"/g)].map(([, key]) => key).sort(), Object.keys(KEYS).sort());
});

test("memory is off until the user says yes, and nothing is remembered before", async () => {
  const { state, memory, api } = setUp();
  assert.deepEqual(await api.read(), { enabled: false, asked: false, values: [] });
  await assert.rejects(api.remember("corso", "Informatica"), /409/);
  assert.equal(state.memories, null);

  // un no si ricorda, così l'assistente non lo chiede più
  await api.setEnabled(false);
  assert.deepEqual(await memory.context(), { enabled: false, asked: true, values: {} });
});

test("once on, the data are shown, given to the agent and forgotten one by one or all", async () => {
  const { memory, api } = setUp();
  // insieme, come quando l'agente accende la memoria e ricorda un dato nello stesso messaggio
  await Promise.all([api.setEnabled(true), api.remember("corso", " Informatica "), api.remember("cellulare", "347")]);
  assert.deepEqual((await api.read()).values, [
    { key: "cellulare", label: "Numero di cellulare", value: "347" },
    { key: "corso", label: "Corso di studio", value: "Informatica" },
  ]);
  const values = { corso: "Informatica", cellulare: "347" };
  assert.deepEqual(await memory.context(), { enabled: true, asked: true, values });

  assert.deepEqual((await api.forget("cellulare")).values.map((item) => item.key), ["corso"]);
  assert.deepEqual(await api.forgetAll(), { enabled: true, asked: true, values: [] });
});

test("turning memory off deletes the data from the browser", async () => {
  const { state, api } = setUp();
  await api.setEnabled(true);
  await api.remember("indirizzo", "via Rossi 1");
  await api.setEnabled(false);
  assert.doesNotMatch(JSON.stringify(state.memories), /via Rossi/);
});

test("only the expected data are remembered", async () => {
  const { api } = setUp();
  await api.setEnabled(true);
  for (const [key, value] of [["iban", "x"], ["constructor", "x"], ["corso", "  "], ["corso", "x".repeat(301)]])
    await assert.rejects(api.remember(key, value), /400/);
  assert.deepEqual((await api.read()).values, []);
});

test("another person on the same browser has another memory", async () => {
  const { state, memory, api } = setUp();
  await api.setEnabled(true);
  await api.remember("cellulare", "347");
  state.owner = "anna";
  assert.deepEqual(await memory.context(), { enabled: false, asked: false, values: {} });
  assert.deepEqual((await api.read()).values, []);
  await api.setEnabled(false);
  state.owner = "mario";
  assert.deepEqual((await memory.context()).values, { cellulare: "347" });
});

test("after a year without use the data are deleted, also if that person does not come back", async () => {
  const { state, memory, api } = setUp();
  await api.setEnabled(true);
  await api.remember("cellulare", "347");
  state.now += RETENTION - 1;
  assert.deepEqual((await memory.context()).values, { cellulare: "347" }); // usarla la tiene viva
  state.now += RETENTION - 1;
  assert.deepEqual((await memory.context()).values, { cellulare: "347" });
  state.now += RETENTION;
  state.owner = "anna";
  await api.setEnabled(false);
  assert.deepEqual(Object.keys(state.memories), ["anna"]);
});
