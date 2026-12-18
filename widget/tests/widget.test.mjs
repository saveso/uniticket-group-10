import { test } from "node:test";
import assert from "node:assert/strict";
import { applyFieldValue, readSetFieldResult } from "../src/components/tools/set-field.tsx";
import { readTicketResult } from "../src/components/tools/ticket-suggestions.tsx";
import {
  FIELD_UPDATE_EVENT,
  readFieldValue,
  reduceFieldUpdate,
} from "../src/django/use-ticket-form.ts";
import { createI18n } from "../src/i18n/index.tsx";
import { releaseModalLock } from "../src/django/htmx.ts";
import { DOCUMENT_URL, readDocument } from "../src/django/document.ts";
import {
  attachFileToField,
  readAttachResult,
  shortFileName,
} from "../src/components/tools/attach-document.tsx";

test("unsupported languages fall back to English", () => {
  for (const language of ["fr", "de-DE", "es_ES"]) {
    const t = createI18n(language);
    assert.equal(t("Invia"), "Send");
    assert.equal(t("Mostra un’altra richiesta", 2), "Show 2 more requests");
  }
  assert.equal(createI18n("it-IT")("Invia"), "Invia");
  assert.equal(createI18n("en-US")("Invia"), "Send");
  assert.equal(createI18n()("Invia"), "Invia");
});

test("ticket results reject malformed data and unsafe URLs", () => {
  const ticket = {
    category_id: 1,
    title: "Certificato",
    structure_name: "Segreteria",
    url: "/ticket/1/",
  };
  assert.deepEqual(readTicketResult({ tickets: [ticket] }), { tickets: [ticket] });
  assert.deepEqual(readTicketResult(JSON.stringify({ tickets: [ticket] })), { tickets: [ticket] });
  assert.deepEqual(readTicketResult({ tickets: [] }), { tickets: [] });
  for (const url of [
    "//evil.test",
    "https://evil.test/",
    "/\\evil.test",
    "/ticket/\n1/",
    "/ticket/1/\n",
    "/ticket/\u0000",
    "/ticket/\u007f",
    "javascript:alert(1)",
  ])
    assert.equal(readTicketResult({ tickets: [{ ...ticket, url }] }), null);
  for (const result of [
    null,
    "{",
    { tickets: [{}] },
    { tickets: [{ ...ticket, category_id: -1 }] },
  ])
    assert.equal(readTicketResult(result), null);
});

test("readFieldValue and FIELD_UPDATE_EVENT handle edits, cleared values, and category resets", () => {
  class FakeInput {
    constructor(props) {
      Object.assign(this, props);
    }
  }
  class FakeSelect {
    constructor(props) {
      Object.assign(this, props);
    }
  }
  globalThis.HTMLInputElement = FakeInput;
  globalThis.HTMLSelectElement = FakeSelect;

  const emptyRoot = { querySelectorAll: () => [] };
  assert.equal(readFieldValue(new FakeInput({ type: "text", value: "Oggetto" }), emptyRoot), "Oggetto");
  assert.equal(readFieldValue(new FakeInput({ type: "text", value: "" }), emptyRoot), "");
  assert.equal(readFieldValue(new FakeInput({ type: "checkbox", checked: true }), emptyRoot), true);

  const cb1 = new FakeInput({ type: "checkbox", name: "tags", value: "a", checked: true });
  const cb2 = new FakeInput({ type: "checkbox", name: "tags", value: "b", checked: false });
  assert.deepEqual(readFieldValue(cb1, { querySelectorAll: () => [cb1, cb2] }), ["a"]);

  const multi = new FakeSelect({ multiple: true, selectedOptions: [{ value: "1" }, { value: "2" }] });
  assert.deepEqual(readFieldValue(multi, emptyRoot), ["1", "2"]);

  const target = new EventTarget();
  let syncState = { category_id: 12, form_fields: {} };
  target.addEventListener(FIELD_UPDATE_EVENT, (event) => {
    syncState = reduceFieldUpdate(syncState, event.detail);
  });

  target.dispatchEvent(
    new CustomEvent(FIELD_UPDATE_EVENT, {
      detail: { category_id: 12, field_id: "subject", value: "Richiesta" },
    }),
  );
  assert.deepEqual(syncState, { category_id: 12, form_fields: { subject: "Richiesta" } });

  target.dispatchEvent(
    new CustomEvent(FIELD_UPDATE_EVENT, {
      detail: { category_id: 12, field_id: "subject", value: "" },
    }),
  );
  assert.deepEqual(syncState, { category_id: 12, form_fields: { subject: "" } });

  target.dispatchEvent(
    new CustomEvent(FIELD_UPDATE_EVENT, {
      detail: { category_id: 99, field_id: null, value: null, reset: true },
    }),
  );
  assert.deepEqual(syncState, { category_id: 99, form_fields: {} });
});

test("readSetFieldResult and applyFieldValue update valid fields, emit sync updates, and ignore invalid ones", () => {
  assert.deepEqual(
    readSetFieldResult(JSON.stringify({ ok: true, field_id: "subject", value: "Test" })),
    { ok: true, field_id: "subject", value: "Test" },
  );
  assert.equal(readSetFieldResult({ ok: false, field_id: "subject", error: "invalid" }), null);
  assert.equal(readSetFieldResult("Form fields successfully updated."), null);

  let syncState = { category_id: 12, form_fields: {} };

  class FakeControl {
    constructor(props) {
      this.events = [];
      Object.assign(this, props);
    }
    dispatchEvent(event) {
      this.events.push(event.type);
      if (event.type === "change") {
        syncState = reduceFieldUpdate(syncState, {
          category_id: 12,
          field_id: this.name,
          value: readFieldValue(this, container),
        });
      }
      return true;
    }
  }
  class FakeInput extends FakeControl {}
  class FakeTextArea extends FakeControl {}
  class FakeSelect extends FakeControl {
    get selectedOptions() {
      return this.options.filter((opt) => opt.selected);
    }
  }

  // Node non ha Document: applyFieldValue lo usa per riconoscere la pagina intera.
  globalThis.Document = class {};
  globalThis.HTMLInputElement = FakeInput;
  globalThis.HTMLTextAreaElement = FakeTextArea;
  globalThis.HTMLSelectElement = FakeSelect;
  globalThis.Event = class {
    constructor(type, init) {
      this.type = type;
      Object.assign(this, init);
    }
  };

  const subject = new FakeInput({ name: "subject", type: "text", value: "" });
  const category = new FakeSelect({
    name: "category",
    multiple: false,
    value: "",
    options: [{ value: "it" }, { value: "lab" }],
  });
  const tagsA = new FakeInput({ name: "tags", type: "checkbox", value: "a", checked: false });
  const tagsB = new FakeInput({ name: "tags", type: "checkbox", value: "b", checked: true });
  const attachment = new FakeInput({ name: "attachment", type: "file", value: "" });
  const rooms = new FakeSelect({
    name: "rooms",
    multiple: true,
    options: [
      { value: "a1", selected: false },
      { value: "b2", selected: false },
    ],
  });
  const privacy = new FakeInput({ name: "privacy", type: "checkbox", value: "si", checked: false });
  // Come un input type=date del browser: un valore che non è una data ISO viene scartato.
  const birth = new FakeInput({ name: "birth", type: "date" });
  Object.defineProperty(birth, "value", {
    get() {
      return this.current ?? "";
    },
    set(next) {
      this.current = /^\d{4}-\d{2}-\d{2}$/.test(next) ? next : "";
    },
  });
  const container = {
    querySelectorAll: () => [subject, category, tagsA, tagsB, attachment, rooms, privacy, birth],
  };

  assert.equal(applyFieldValue("subject", "Cavi HDMI", container), true);
  assert.equal(subject.value, "Cavi HDMI");
  assert.deepEqual(subject.events, ["change"]);
  assert.deepEqual(syncState.form_fields, { subject: "Cavi HDMI" });

  assert.equal(applyFieldValue("category", "it", container), true);
  assert.equal(category.value, "it");
  assert.deepEqual(syncState.form_fields, { subject: "Cavi HDMI", category: "it" });

  assert.equal(applyFieldValue("tags", ["a"], container), true);
  assert.equal(tagsA.checked, true);
  assert.equal(tagsB.checked, false);
  assert.deepEqual(syncState.form_fields, { subject: "Cavi HDMI", category: "it", tags: ["a"] });

  // L'agente può mandare una sola opzione come testo: vale come lista di un elemento.
  assert.equal(applyFieldValue("tags", "b", container), true);
  assert.equal(tagsA.checked, false);
  assert.equal(tagsB.checked, true);
  assert.deepEqual(syncState.form_fields.tags, ["b"]);
  assert.equal(applyFieldValue("tags", "z", container), false);
  assert.equal(tagsB.checked, true);

  assert.equal(applyFieldValue("rooms", "b2", container), true);
  assert.deepEqual(
    rooms.options.map((opt) => opt.selected),
    [false, true],
  );
  assert.deepEqual(syncState.form_fields.rooms, ["b2"]);

  // Una scelta multipla con una sola opzione è una casella sola, ma riceve comunque una lista.
  assert.equal(applyFieldValue("privacy", ["si"], container), true);
  assert.equal(privacy.checked, true);
  assert.equal(applyFieldValue("privacy", [], container), true);
  assert.equal(privacy.checked, false);

  assert.equal(applyFieldValue("unknown_field", "x", container), false);
  assert.equal(applyFieldValue("csrfmiddlewaretoken", "x", container), false);
  assert.equal(applyFieldValue("attachment", "file.pdf", container), false);
  assert.equal(applyFieldValue("subject", { invalid: true }, container), false);
  assert.equal(applyFieldValue("category", "non_existent_option", container), false);

  // Un valore che il campo scarta non conta come applicato; svuotarlo sì.
  assert.equal(applyFieldValue("birth", "2002-12-31", container), true);
  assert.equal(applyFieldValue("birth", "31/12/2002", container), false);
  assert.equal(birth.value, "");
  assert.equal(applyFieldValue("birth", null, container), true);
});

test("readDocument sends the file to Django and shows its error messages", async () => {
  const sent = [];
  const answer = (status, body) => async (url, init) => {
    sent.push({ url, init });
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  };
  const file = new File(["%PDF-1.7"], "contratto.pdf", { type: "application/pdf" });

  const read = await readDocument(
    answer(200, { name: "contratto.pdf", pages: 2, text: "Titolare: prof. Ferri" }),
    file,
  );
  assert.deepEqual(read, {
    name: "contratto.pdf",
    pages: 2,
    text: "Titolare: prof. Ferri",
    ocr: false,
  });
  const photo = await readDocument(
    answer(200, { name: "contratto.jpg", pages: 1, text: "Titolare: prof. Ferri", ocr: true }),
    new File(["\xff\xd8\xff"], "contratto.jpg", { type: "image/jpeg" }),
  );
  assert.equal(photo.ocr, true);
  assert.equal(sent[0].url, DOCUMENT_URL);
  assert.equal(sent[0].init.method, "POST");
  assert.equal(sent[0].init.body.get("file").name, "contratto.pdf");

  await assert.rejects(
    readDocument(answer(422, { detail: "Il PDF è protetto da password." }), file),
    /password/,
  );
  await assert.rejects(readDocument(answer(500, "errore"), file), /Non riesco a leggere/);
  await assert.rejects(
    readDocument(answer(200, { name: "vuoto.pdf", text: "" }), file),
    /Non riesco a leggere/,
  );
});

test("attachFileToField puts the chat document in the form's file field, with a name uniTicket accepts", () => {
  class FakeDataTransfer {
    constructor() {
      const files = [];
      this.files = files;
      this.items = { add: (file) => files.push(file) };
    }
  }
  globalThis.DataTransfer = FakeDataTransfer;
  const events = [];
  const input = {
    name: "contratto",
    disabled: false,
    files: null,
    dispatchEvent: (event) => events.push(event.type),
  };
  const container = { querySelectorAll: () => [input] };
  const file = new File(["%PDF"], "contratto di assegno di ricerca firmato dal direttore 2026.pdf", {
    type: "application/pdf",
  });

  assert.equal(attachFileToField("altro", file, container), false);
  assert.equal(attachFileToField("contratto", file, container), true);
  assert.equal(input.files.length, 1);
  assert.equal(input.files[0].name.length, 50);
  assert.ok(input.files[0].name.endsWith(".pdf"));
  assert.deepEqual(events, ["change"]);
  delete globalThis.DataTransfer;
  assert.equal(attachFileToField("contratto", file, container), false);

  assert.equal(shortFileName("breve.pdf"), "breve.pdf");
  assert.deepEqual(readAttachResult('{"ok": true, "field_id": "contratto", "name": "c.pdf"}'), {
    ok: true,
    field_id: "contratto",
    name: "c.pdf",
  });
  assert.equal(readAttachResult('{"ok": false}'), null);
});

test("releaseModalLock gives the page its scroll back when the confirmation dialog is gone", () => {
  const page = ({ open = false, locked = true, attributes = {}, style = {} } = {}) => {
    const classes = new Set(locked ? ["modal-open", "pagina"] : ["pagina"]);
    const body = {
      attributes: { ...attributes },
      styles: { overflow: "hidden", "padding-right": "15px", ...style },
      classes,
      classList: { contains: (name) => classes.has(name), remove: (name) => classes.delete(name) },
      style: {
        setProperty: (name, value) => (body.styles[name] = value),
        removeProperty: (name) => delete body.styles[name],
      },
      getAttribute: (name) => (name in body.attributes ? body.attributes[name] : null),
      removeAttribute: (name) => delete body.attributes[name],
    };
    const backdrop = { removed: false, remove: () => (backdrop.removed = true) };
    const doc = {
      body,
      querySelector: (selector) => (selector === ".modal.show" && open ? {} : null),
      querySelectorAll: (selector) => (selector === ".modal-backdrop" ? [backdrop] : []),
    };
    return { doc, body, backdrop };
  };

  const gone = page();
  releaseModalLock(gone.doc);
  assert.deepEqual(gone.body.styles, {});
  assert.deepEqual([...gone.body.classes], ["pagina"]);
  assert.equal(gone.backdrop.removed, true);

  const saved = page({ attributes: { "data-bs-overflow": "auto" } });
  releaseModalLock(saved.doc);
  assert.deepEqual(saved.body.styles, { overflow: "auto" });
  assert.deepEqual(saved.body.attributes, {});

  const open = page({ open: true });
  releaseModalLock(open.doc);
  assert.equal(open.body.styles.overflow, "hidden");
  assert.equal(open.backdrop.removed, false);

  const free = page({ locked: false, style: { overflow: "scroll" } });
  releaseModalLock(free.doc);
  assert.equal(free.body.styles.overflow, "scroll");
  assert.equal(free.backdrop.removed, false);
});
