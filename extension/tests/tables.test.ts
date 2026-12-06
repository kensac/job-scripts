import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { tableProblems } from "../adapters/table-format.js";
import { selectorProblem } from "../adapters/select.js";
import { readFileSync } from "node:fs";
import path from "node:path";
import { root, tableFiles } from "./table-helpers";

// The checks every bundled form table passes, one test per table, found by
// listing adapters/tables/: a new table is checked without editing this file.
// A system's own cases go in tests/table-<system>.test.ts, and the reader's
// behaviour in tests/table-reader.test.ts.

// Every string a table holds that is a selector, by the key it sits under.
function tableSelectors(value: unknown, key = ""): string[] {
  if (typeof value === "string") return ["system", "label", "fact", "date", "text", "pages", "skip"].includes(key) ? [] : [value];
  if (Array.isArray(value)) return value.flatMap(v => tableSelectors(v, key));
  if (value && typeof value === "object") return Object.entries(value).flatMap(([k, v]) => tableSelectors(v, k === "fields" ? "" : k));
  return [];
}

const handwritten = Object.keys(JSON.parse(readFileSync(path.join(root, "adapters/hosts.json"), "utf8")));

test("there are bundled form tables to check", () => {
  assert.ok(tableFiles.length > 0);
});

for (const file of tableFiles) {
  test(`${file} is a table the reader can run, filed under its own system, every selector readable`, () => {
    const t = JSON.parse(readFileSync(path.join(root, "adapters/tables", file), "utf8"));
    assert.deepEqual(tableProblems(t), []);
    assert.equal(file, `${t.system}.json`);
    assert.ok(!handwritten.includes(t.system), `${t.system} also has a handwritten reader`);
    const doc = new JSDOM("").window.document;
    assert.deepEqual(tableSelectors(t).map(s => selectorProblem(s, doc)).filter(Boolean), []);
  });
}

test("the format refuses a table that names a fill method or an unknown row key", () => {
  const base = { system: "x", label: "X", pages: ["https://x.example/*"], facts: [], done: ["#ok"] };
  assert.deepEqual(tableProblems(base), []);
  assert.ok(tableProblems({ ...base, method: "click" }).some(p => p.includes("unknown key method")));
  assert.ok(tableProblems({ ...base, entries: [{ fact: "education", list: "li", add: "button", fields: { university: "input" } }] }).length);
  assert.ok(tableProblems({ ...base, pages: ["http://x.example/*"] }).length);
  assert.ok(tableProblems({ ...base, entries: [{ fact: "education", list: "li", add: "b", fields: { start: { control: "input", date: "dd.mm" } } }] }).length);
  assert.ok(tableProblems({ ...base, questions: [{ box: "div", label: "span", control: "input", method: "click" }] }).some(p => p.includes("unknown key method")));
  assert.ok(tableProblems({ ...base, questions: [{ box: "div", label: "span", choices: "input", choise_label: "span" }] }).length);
});

test("the format takes pickers on facts and entry fields, and a table without done", () => {
  const base = { system: "x", label: "X", pages: ["https://x.example/*"], facts: [] };
  assert.deepEqual(tableProblems(base), []);
  assert.deepEqual(tableProblems({ ...base, facts: [{ fact: "location", control: "input", picker: { option: "li", search: true } }] }), []);
  assert.ok(tableProblems({ ...base, facts: [{ fact: "location", control: "input", picker: { option: "li", typed: true } }] }).some(p => p.includes("unknown key typed")));
  assert.ok(tableProblems({ ...base, facts: [{ fact: "location", control: "input", picker: { label: "span" } }] }).length);
  assert.deepEqual(tableProblems({ ...base, entries: [{ fact: "experience", list: "li", add: "b", fields: { company: { control: "input", picker: { option: "li", search: true } } } }] }), []);
});
