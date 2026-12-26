import { test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { AssistantRuntimeProvider, useLocalRuntime } from "@assistant-ui/react";
import { Widget } from "../src/components/widget.tsx";

function Page({ memory }) {
  const runtime = useLocalRuntime({ run: async () => ({ content: [] }) });
  return createElement(
    AssistantRuntimeProvider,
    { runtime },
    createElement(Widget, { initiallyOpen: true, memory }),
  );
}

test("the settings go away where nobody remembers the data", () => {
  const all = renderToStaticMarkup(createElement(Page));
  assert.match(all, /assistant-header-button[^>]*aria-pressed/);

  const less = renderToStaticMarkup(createElement(Page, { memory: false }));
  assert.doesNotMatch(less, /aria-pressed/);
  assert.match(less, /assistant-attach/);
});
