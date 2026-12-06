import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";

// A phone box the page draws with its dialing code in it (Recruitee's
// "+1", 2026-12-06) holds no number yet, and a number typed there keeps the
// code in front: over it, a library reading the box takes the number's first
// digits for a code of their own.

const demo = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], form: "#f", facts: [{ fact: "phone_digits", control: "input#tel" }] };

test("a phone box holding only its dialing code is blank, and a number keeps the code", async () => {
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="f"><input type="tel" id="tel" value="+1"></form></body></html>');
  const adapter = createTableAdapter(demo, page.context)!;
  const [phone] = await adapter.read();
  assert.equal(adapter.current(phone!), "");
  page.operation.start();
  assert.equal(await adapter.fill(phone!, "5550100199", null), true);
  page.operation.finish();
  assert.equal((page.document.getElementById("tel") as HTMLInputElement).value, "+1 5550100199");
  assert.equal(adapter.current(phone!), "+1 5550100199");
  page.close();
});

test("a number with its own code, or a box with more than a code, is left as it is", async () => {
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="f"><input type="tel" id="tel" value="+44"></form></body></html>');
  const adapter = createTableAdapter(demo, page.context)!;
  const [phone] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(phone!, "+1 555 010 0199", null), true);
  page.operation.finish();
  assert.equal((page.document.getElementById("tel") as HTMLInputElement).value, "+1 555 010 0199");
  assert.equal(adapter.current(phone!), "+1 555 010 0199");
  page.close();
});
