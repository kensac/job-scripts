import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { tableProblems } from "../adapters/table-format.js";

// A text box the page draws with a value that is no answer (TriNet Hire's
// salary box opens on "$ 0", 2026-12-06): a fact's `empty: {text}` names the
// words, one or a list, and the box reads as unanswered while it shows them.
const demo = (fact: Record<string, unknown>) => ({ system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [{ fact: "desired_salary", control: "#salary", ...fact }] });

test("a box's empty value may be named by its words", async () => {
  assert.deepEqual(tableProblems(demo({ empty: { text: "$ 0" } })), []);
  assert.deepEqual(tableProblems(demo({ empty: { text: ["$ 0", "$ 0.00"] } })), []);
  assert.ok(tableProblems(demo({ empty: { text: "" } })).length);
  assert.ok(tableProblems(demo({ empty: { text: [] } })).length);
  assert.ok(tableProblems(demo({ empty: "#salary" })).length);
  assert.ok(tableProblems(demo({ empty: { text: "$ 0", also: "x" } })).length);
  // A picker names its own placeholder, and choices have no box.
  assert.ok(tableProblems(demo({ empty: { text: "$ 0" }, picker: { option: "li" } })).length);

  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input id="salary" type="text" value="$ 0"></body></html>');
  const box = page.document.getElementById("salary") as HTMLInputElement;
  const adapter = createTableAdapter(demo({ empty: { text: ["$ 0", "$ 0.00"] } }), page.context)!;
  const [salary] = await adapter.read();
  assert.equal(adapter.current(salary!), "");
  box.value = "$  0.00 ";
  assert.equal(adapter.current(salary!), "");
  box.value = "$ 85,000";
  assert.equal(adapter.current(salary!), "$ 85,000");
  box.value = "$ 10";
  assert.equal(adapter.current(salary!), "$ 10");
  page.close();
});

test("a box without an empty value counts what it holds", async () => {
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input id="salary" type="text" value="$ 0"></body></html>');
  const adapter = createTableAdapter(demo({}), page.context)!;
  const [salary] = await adapter.read();
  assert.equal(adapter.current(salary!), "$ 0");
  page.close();
});
