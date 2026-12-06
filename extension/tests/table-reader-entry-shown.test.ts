import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { tableProblems } from "../adapters/table-format.js";
import { jsdomPage } from "./jsdom-page";

// An entry field's `shown`: where an entry shows a value its control no
// longer holds (a list that empties its search box once it takes a pick).

test("an entry list that empties its box once it takes a pick is read by what the entry shows", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [],
    entries: [{
      fact: "education", list: "#schools > li", add: "#add",
      fields: { school: { control: "input.school", shown: ".picked" }, degree: "input.degree" },
    }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><ul id="schools"><li><span class="picked">Stanford University</span>' +
    '<input class="school"><input class="degree"></li></ul><button id="add">Add</button></body></html>');
  let added = 0;
  page.document.getElementById("add")!.addEventListener("click", () => added++);
  page.context.profile = { education: [{ school: "Stanford University", degree: "Bachelor's" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const group = (await adapter.read()).find(f => f.fact === "education")!;
  assert.equal(adapter.current(group), "1 entries");
  page.operation.start();
  await adapter.fill(group, "", null);
  page.operation.finish();
  assert.equal(added, 0);
  assert.equal((page.document.querySelector("input.school") as HTMLInputElement).value, "");
  assert.equal((page.document.querySelector("input.degree") as HTMLInputElement).value, "Bachelor's");
  assert.ok(tableProblems({ ...demo, entries: [{ ...demo.entries[0]!, fields: { school: { control: "input", shown: 3 } } }] }).length);
  page.close();
});
