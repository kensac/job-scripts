import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";

// A fill never submits a form. A submit input submits the form it sits in
// when clicked, whatever the page meant it for: TalNet's "Add another" is
// one, and pressing it posts the half-filled application.

test("an entry's add control that would submit the form is left for the person", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [],
    entries: [{ fact: "education", list: "#schools > li", add: "input[value='Add another']", fields: { school: "input.school" } }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="app"><ul id="schools"><li><input class="school"></li></ul>' +
    '<input type="submit" value="Add another"></form></body></html>');
  let submitted = 0;
  page.document.getElementById("app")!.addEventListener("submit", (e) => { submitted++; e.preventDefault(); });
  page.context.profile = { education: [{ school: "Stanford University" }, { school: "MIT" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const group = (await adapter.read()).find(f => f.fact === "education")!;
  page.operation.start();
  await adapter.fill(group, "", null);
  page.operation.finish();
  assert.equal(submitted, 0);
  // The editor the page showed still takes the first row.
  assert.equal((page.document.querySelector("input.school") as HTMLInputElement).value, "Stanford University");
  page.close();
});
