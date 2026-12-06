import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { selectAll, selectorProblem } from "../adapters/select.js";
test("has-text", () => {
  const dom = new JSDOM(`<div id=f><div class="row"><div class="labelText">Street  Address</div><input id=a class="FieldInput"></div>
  <div class="row" hidden="hidden"><div class="labelText">Address</div><input id=b class="FieldInput"></div>
  <div class="row"><label>City</label><input id=c></div><button id=d>Add Education</button><ul><li id=e>x</li><li id=g>y</li></ul></div>`);
  const d = dom.window.document;
  const ids = (s: string, r: any = d) => selectAll(s, r).map(e => e.id);
  assert.deepEqual(ids('*:has(> div[class*="labelText"]:has-text("address"):not(:is([hidden="hidden"] *))) input[class*="FieldInput"]'), ["a"]);
  assert.deepEqual(ids('*:not([hidden]):has(> div[class*="labelText"]:has-text("address")) input'), ["a"]);
  assert.deepEqual(ids('button:has-text("add education")'), ["d"]);
  assert.deepEqual(ids('div.row:has(label:has-text("City")) > input, button:has-text("Add")'), ["c", "d"]);
  assert.deepEqual(ids(':scope > li:has-text("y")', d.querySelector("ul")), ["g"]);
  assert.deepEqual(ids('label:has-text("City") ~ input'), ["c"]);
  assert.deepEqual(ids('div:has(~ button:has-text("Add")) input'), ["a", "b", "c"]);
  assert.deepEqual(ids('li:not(:has-text("x"))'), ["g"]);
  assert.deepEqual(ids(`div [id="d"]:has-text("education")`), ["d"]);
  assert.equal(selectorProblem('button:has-text(Add)', d), 'button:has-text(Add): :has-text takes a quoted string: Add');
  assert.equal(selectorProblem('div:has-text("x") [[', d) !== null, true);
  assert.equal(selectorProblem('div:has-text("x") input', d), null);
});
test("a :has() inside a :has() is read by hand", () => {
  const dom = new JSDOM(`<div id=q><div><label for="question-1">Q</label></div><div><select name="questionnaire.1"></select></div></div><div id=r><div><strong>x</strong></div></div>`);
  const d = dom.window.document;
  const ids = (s: string) => selectAll(s, d).map(e => e.id);
  assert.deepEqual(ids('div:has(> div:has(label[for^="question-"])):has(> div:has(select))'), ["q"]);
  assert.deepEqual(ids('body > div:not(:has(> div:has(select)))'), ["r"]);
});
