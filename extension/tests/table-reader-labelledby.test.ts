import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";

// A choice's words from what its aria-labelledby names (choices drawn as
// role="radio" elements labelled elsewhere).

test("a choice drawn as role=radio is named by the elements its aria-labelledby points at", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"],
    facts: [{ fact: "first_name", control: "#first" }],
    questions: [{ box: ".q", label: "p.ask", choices: "[role=\"radio\"]" }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input id="first"><div class="q"><p class="ask">Do you need sponsorship?</p>' +
    '<div role="radiogroup"><div role="radio" aria-checked="false" aria-labelledby="l1"><input type="radio" aria-hidden="true" value="Yes"><div id="l1"><p>Yes, now</p></div></div>' +
    '<div role="radio" aria-checked="false" aria-labelledby="l2"><input type="radio" aria-hidden="true" value="No"><div id="l2"><p>No</p></div></div></div></div></body></html>');
  const adapter = createTableAdapter(demo, page.context)!;
  const field = (await adapter.read()).find(f => !f.fact);
  assert.deepEqual(field!.options, ["Yes, now", "No"]);
  page.close();
});
