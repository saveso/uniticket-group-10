import { test } from "node:test";
import assert from "node:assert/strict";
import {
  datePickerOptions,
  loadMissingAssets,
  pageAssets,
  setUpDatePickers,
} from "../src/django/page-assets.ts";

const BASE = "http://localhost:8000/tickets/new/ict/sso/";
const FORM_PAGE = `
<head><link rel="stylesheet" href="/static/css/bootstrap-italia.min.css"><script src="/static/js/jquery-4.0.0.min.js"></script></head>
<body>
<div id="assistant-page-content"><input class="form-control uniticket-datetimepicker" name="quando"></div>
<link href="/static/css/font-awesome.min.css" media="all" rel="stylesheet">
<link href="/static/css/bootstrap-datetimepicker.min.css" media="all" rel="stylesheet">
<script src="/static/js/datetimepicker/moment.min.js"></script>
<script src="/static/js/formset_js.js"></script>
<script src="/static/js/datetimepicker/bootstrap-datetimepicker.js"></script>
<script src="/static/js/formset_js.js"></script>
<script>
$(function () {
    $('.uniticket-datetimepicker').datetimepicker({
        format:"DD/MM/yyyy HH:mm",
        showTodayButton:true,
        locale: "it"
    });
});
</script>
</body>`;

test("pageAssets lists a page's scripts and stylesheets in order, once each", () => {
  assert.deepEqual(
    pageAssets(FORM_PAGE, BASE).map((asset) => `${asset.kind} ${new URL(asset.url).pathname}`),
    [
      "style /static/css/bootstrap-italia.min.css",
      "script /static/js/jquery-4.0.0.min.js",
      "style /static/css/font-awesome.min.css",
      "style /static/css/bootstrap-datetimepicker.min.css",
      "script /static/js/datetimepicker/moment.min.js",
      "script /static/js/formset_js.js",
      "script /static/js/datetimepicker/bootstrap-datetimepicker.js",
    ],
  );
  assert.deepEqual(
    pageAssets("<script>inline()</script><link rel='icon' href='/x.ico'>", BASE),
    [],
  );
});

test("loadMissingAssets loads only what the open page lacks, scripts one after the other", async () => {
  const order = [];
  const head = {
    appendChild(element) {
      order.push(`${element.kind} ${new URL(element.src || element.href).pathname}`);
      // il browser carica lo script: avvisa con "load" un po' dopo
      setTimeout(() => element.listeners.load?.(), 5);
      return element;
    },
  };
  const doc = {
    baseURI: BASE,
    scripts: [{ src: "http://localhost:8000/static/js/jquery-4.0.0.min.js" }],
    head,
    querySelectorAll: () => [{ href: "http://localhost:8000/static/css/bootstrap-italia.min.css" }],
    createElement(tag) {
      const element = { kind: tag, listeners: {}, src: "", href: "" };
      element.addEventListener = (name, listener) => (element.listeners[name] = listener);
      return element;
    },
  };
  const loaded = await loadMissingAssets(FORM_PAGE, doc, 1000);
  assert.deepEqual(
    loaded.map((url) => new URL(url).pathname),
    [
      "/static/css/font-awesome.min.css",
      "/static/css/bootstrap-datetimepicker.min.css",
      "/static/js/datetimepicker/moment.min.js",
      "/static/js/formset_js.js",
      "/static/js/datetimepicker/bootstrap-datetimepicker.js",
    ],
  );
  assert.deepEqual(order, [
    "link /static/css/font-awesome.min.css",
    "link /static/css/bootstrap-datetimepicker.min.css",
    "script /static/js/datetimepicker/moment.min.js",
    "script /static/js/formset_js.js",
    "script /static/js/datetimepicker/bootstrap-datetimepicker.js",
  ]);
});

test("datePickerOptions reads the page's options, with uniTicket's defaults", () => {
  assert.deepEqual(datePickerOptions(FORM_PAGE), {
    format: "DD/MM/yyyy HH:mm",
    locale: "it",
    showTodayButton: true,
  });
  assert.deepEqual(datePickerOptions("<p>niente calendario</p>", "en"), {
    format: "DD/MM/yyyy HH:mm",
    locale: "en",
    showTodayButton: true,
  });
});

test("setUpDatePickers waits for the plugin and sets up only the fields without a calendar", async () => {
  const ready = { name: "pronto", picker: true };
  const bare = { name: "nudo", picker: false };
  const page = { querySelectorAll: () => [ready, bare] };
  const calls = [];
  const jquery = (elements) => ({
    data: () => (Array.isArray(elements) ? undefined : elements.picker || undefined),
    datetimepicker: (options) => calls.push([elements.map((e) => e.name), options]),
  });
  jquery.fn = {};
  setTimeout(() => (jquery.fn.datetimepicker = () => {}), 150);
  const options = datePickerOptions(FORM_PAGE);
  assert.equal(await setUpDatePickers(page, options, jquery, 1000), 1);
  assert.deepEqual(calls, [[["nudo"], options]]);

  // senza plugin entro l'attesa, o senza campi, non fa niente
  const never = Object.assign(() => ({ data: () => undefined }), { fn: {} });
  assert.equal(await setUpDatePickers(page, options, never, 200), 0);
  assert.equal(await setUpDatePickers({ querySelectorAll: () => [] }, options, jquery, 200), 0);
  assert.equal(await setUpDatePickers(page, options, undefined, 200), 0);
});
