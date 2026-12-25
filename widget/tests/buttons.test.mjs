import { test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { AssistantRuntimeProvider, useLocalRuntime } from "@assistant-ui/react";
import { Widget } from "../src/components/widget.tsx";
import { DocumentContext } from "../src/django/document.ts";

const document = { attached: null, reading: false, error: "", sentFile: () => null };

function Page({ enabled, memory }) {
  const runtime = useLocalRuntime({ run: async () => ({ content: [] }) });
  return createElement(
    AssistantRuntimeProvider,
    { runtime },
    createElement(
      DocumentContext.Provider,
      { value: { ...document, enabled } },
      createElement(Widget, { initiallyOpen: true, memory }),
    ),
  );
}

test("the buttons for documents and settings go away where nobody answers them", () => {
  const all = renderToStaticMarkup(createElement(Page, { enabled: true }));
  assert.match(all, /assistant-attach/);
  assert.match(all, /assistant-header-button[^>]*aria-pressed/);

  const less = renderToStaticMarkup(createElement(Page, { enabled: false, memory: false }));
  assert.doesNotMatch(less, /assistant-attach|type="file"|aria-pressed/);
  assert.match(less, /<textarea/);
});
