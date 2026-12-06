import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Polymer (`jobs.polymer.co/<company>/<id>`, the form
// under the posting): name, email, phone, location, the profile links a
// company asks for (LinkedIn, Twitter, GitHub, website), and the resume.
// Every other row is a question by its own label, required when the page
// marks it "(required)". The page's Subscribe box, which also asks for an
// email, is not the form.

const THEMIS = "https://jobs.polymer.co/themis/40415";

test("Polymer's table reads the contact rows and the company's questions", async () => {
  const page = jsdomPage(THEMIS, fixture("polymer-themis.html"));
  const adapter = createTableAdapter(table("polymer"), page.context)!;
  assert.equal(adapter.host, "polymer");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["full_name", "email", "phone", "location", "resume"]);
  const why = byLabel(fields, "We are a high-growth startup.");
  assert.deepEqual([why.kind, why.required], ["long", true]);
  assert.equal(byLabel(fields, "What's the coolest thing you've done with AI").required, true);
  // The contact rows are facts, not questions too.
  assert.equal(fields.filter(f => !f.fact).length, 2);
  page.operation.start();
  assert.equal(await adapter.fill(why, "Because.", null), true);
  page.operation.finish();
  assert.equal(adapter.current(why), "Because.");
  assert.match(adapter.submitButton()?.textContent || "", /Submit application/);
  page.close();
});
