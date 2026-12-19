import { test } from "node:test";
import assert from "node:assert/strict";
import { applyFieldValue } from "../src/components/tools/set-field.tsx";

// Come nel modulo "Richiesta certificati - DISU": nello schema l'opzione inizia con "\r\n", nella pagina con "\n".
const SCHEMA_VALUE = "\r\nDECADENZA CON ANNI ACCADEMICI ED ESAMI";
const PAGE_VALUE = "\nDECADENZA CON ANNI ACCADEMICI ED ESAMI";

class FakeControl {
  constructor(props) {
    this.events = [];
    Object.assign(this, props);
  }
  dispatchEvent(event) {
    this.events.push(event.type);
    return true;
  }
}
class FakeInput extends FakeControl {}
class FakeSelect extends FakeControl {}

function setUp() {
  globalThis.Document = class {};
  globalThis.HTMLInputElement = FakeInput;
  globalThis.HTMLTextAreaElement = class {};
  globalThis.HTMLSelectElement = FakeSelect;
  globalThis.Event = class {
    constructor(type, init) {
      this.type = type;
      Object.assign(this, init);
    }
  };
}

test("an option that starts with a newline is found whether it comes with \\r\\n or \\n", () => {
  setUp();
  const name = "il_rilascio_del_i_seguente_i_certificato_i:";
  const boxes = ["DECADENZA", "\nDECADENZA CON ANNI ACCADEMICI", PAGE_VALUE].map(
    (value) => new FakeInput({ name, type: "checkbox", value, checked: false }),
  );
  const radios = ["\nSÌ", "\nNO"].map(
    (value) => new FakeInput({ name: "scelta", type: "radio", value }),
  );
  const select = new FakeSelect({
    name: "corso",
    multiple: false,
    value: "",
    options: [{ value: "" }, { value: "\nINFORMATICA" }],
  });
  const container = { querySelectorAll: () => [...boxes, ...radios, select] };

  assert.equal(applyFieldValue(name, [SCHEMA_VALUE], container), true);
  assert.deepEqual(
    boxes.map((box) => box.checked),
    [false, false, true],
  );

  assert.equal(applyFieldValue("scelta", "\r\nNO", container), true);
  assert.deepEqual(
    radios.map((radio) => Boolean(radio.checked)),
    [false, true],
  );

  // la pagina tiene il suo valore: è quello che il browser manda a uniTicket
  assert.equal(applyFieldValue("corso", "\r\nINFORMATICA", container), true);
  assert.equal(select.value, "\nINFORMATICA");

  // un'opzione che non c'è resta un errore
  assert.equal(applyFieldValue(name, ["DECADENZA CON PIANO"], container), false);
});
