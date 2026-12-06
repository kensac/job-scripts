import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { tableProblems } from "../adapters/table-format.js";

// A list button whose placeholder is only its words (Comeet's "Choose",
// 2026-12-06), with no element to mark it: a picker's `empty: {text}` names
// them, and the control reads as unanswered while it shows them.
test("a picker's placeholder may be named by its words", async () => {
  const picker = (empty: unknown) => ({ system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [{ fact: "state", control: "#state", picker: { option: "#menu li", empty } }] });
  assert.deepEqual(tableProblems(picker({ text: "Choose" })), []);
  assert.ok(tableProblems(picker({ text: "" })).length);
  assert.ok(tableProblems(picker({ text: "Choose", also: "x" })).length);
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><button id="state">Choose </button><ul id="menu"><li>Ohio</li><li>Iowa</li></ul></body></html>');
  const doc = page.document;
  const adapter = createTableAdapter(picker({ text: "choose" }), page.context)!;
  const [state] = await adapter.read();
  assert.equal(adapter.current(state!), "");
  doc.getElementById("state")!.textContent = "Iowa";
  assert.equal(adapter.current(state!), "Iowa");
  page.close();
});
