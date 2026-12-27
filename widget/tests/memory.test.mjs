import { test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { AssistantRuntimeProvider, useLocalRuntime } from "@assistant-ui/react";
import { PanelContent } from "../src/components/widget.tsx";
import { memoryApi, readMemory } from "../src/django/memory.ts";
import { readRememberResult, readSwitchResult } from "../src/components/tools/memory-tools.tsx";

const STATE = {
  enabled: true,
  asked: true,
  values: [{ key: "corso", label: "Corso di studio", value: "Informatica" }],
};

test("only a well formed memory is read", () => {
  assert.deepEqual(readMemory(STATE), STATE);
  assert.deepEqual(
    readMemory({ ...STATE, values: [...STATE.values, { key: "x" }, "y"] }).values,
    STATE.values,
  );
  for (const broken of [
    null,
    "x",
    { enabled: "sì", asked: true, values: [] },
    { enabled: true, asked: true },
  ])
    assert.equal(readMemory(broken), null);
});

test("the memory api calls Django with the right method, address and body", async () => {
  const calls = [];
  const request = async (url, init = {}) => {
    calls.push([init.method ?? "GET", url, init.body ?? null]);
    return { ok: true, json: async () => STATE };
  };
  const api = memoryApi(request);
  await api.read();
  await api.setEnabled(true);
  await api.remember("corso", "Informatica");
  await api.forget("corso");
  await api.forgetAll();
  assert.deepEqual(calls, [
    ["GET", "/api/assistant/memory/", null],
    ["POST", "/api/assistant/memory/", '{"enabled":true}'],
    ["POST", "/api/assistant/memory/values/", '{"key":"corso","value":"Informatica"}'],
    ["DELETE", "/api/assistant/memory/values/corso/", null],
    ["DELETE", "/api/assistant/memory/", null],
  ]);

  const refused = memoryApi(async () => ({ ok: false, status: 409, json: async () => ({}) }));
  await assert.rejects(refused.remember("corso", "Informatica"));
});

test("writes reach Django one after the other, in order", async () => {
  // l'accensione risponde più lentamente del dato: il dato deve comunque partire dopo
  const done = [];
  const request = async (url, init = {}) => {
    const body = init.body ?? "";
    await new Promise((resolve) => setTimeout(resolve, body.includes("enabled") ? 30 : 1));
    done.push(body);
    return { ok: true, json: async () => STATE };
  };
  const api = memoryApi(request);
  await Promise.all([api.setEnabled(true), api.remember("cellulare", "3471234567")]);
  assert.deepEqual(done, ['{"enabled":true}', '{"key":"cellulare","value":"3471234567"}']);
});

test("the cards act only on a result that went well", () => {
  assert.deepEqual(readRememberResult('{"ok": true, "key": "corso", "value": "Informatica"}'), {
    ok: true,
    key: "corso",
    value: "Informatica",
  });
  assert.equal(readRememberResult('{"ok": false}'), null);
  assert.deepEqual(readSwitchResult({ ok: true, enabled: false, restored: true }), {
    ok: true,
    enabled: false,
  });
  assert.equal(readSwitchResult("non json"), null);
});

test("behind the settings the chat is hidden, not taken away: its cards would act again", () => {
  const Panel = (props) => {
    const runtime = useLocalRuntime({ run: async () => ({ content: [] }) });
    return createElement(AssistantRuntimeProvider, { runtime }, createElement(PanelContent, props));
  };
  const drawn = (settings) => renderToStaticMarkup(createElement(Panel, { settings }));
  assert.match(drawn(true), /class="assistant-settings"/);
  assert.match(drawn(true), /class="assistant-thread" hidden=""/);
  assert.doesNotMatch(drawn(false), /class="assistant-settings"|class="assistant-thread" hidden/);
  assert.match(drawn(false), /class="assistant-thread"/);
});
