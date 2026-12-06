import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, byLabel } from "./table-helpers";

// What the table fills. Cursor's careers pages (`cursor.com/careers/<role>`,
// the form on the posting's own page): full name, email, the resume, and the
// LinkedIn and GitHub boxes, found by their labels. Every other row is a
// question by its own label: a radio group, or a text, url or email box.
//
// This table is a converted baseline, not yet checked against a live form:
// Cursor had no open positions, so no form could be seen. It was carried
// over once from the earlier extension table, as the sign-in-gated systems
// were. Not carried over: the earlier table's exclusion of its own
// field-entry blocks, and the check that a success message is shown rather
// than hidden. The markup below is written from the table's own selectors;
// the first fill of a live form will fix the table.

const POSTING = "https://cursor.com/careers/software-engineer";

const FORM = `<main class="section--longform">
  <form>
    <div><label for="n">Name</label><input type="text" id="n" name="_systemfield_name"></div>
    <div><label for="e">Email</label><input type="email" id="e" name="_systemfield_email"></div>
    <div><label for="r">Resume</label><input type="file" id="r" name="_systemfield_resume"></div>
    <div><label for="l">LinkedIn profile</label><input type="text" id="l" name="q1"></div>
    <div><label for="g">GitHub</label><input type="url" id="g" name="q2"></div>
    <div><label for="w">Why Cursor?</label><textarea id="w" name="q3"></textarea></div>
    <div><label for="y">Are you in San Francisco?</label>
      <label><input type="radio" name="sf" value="yes">Yes</label><label><input type="radio" name="sf" value="no">No</label></div>
    <button type="submit">Submit application</button>
  </form>
</main>`;

test("Cursor's table reads its facts and its questions", async () => {
  const page = jsdomPage(POSTING, FORM);
  const adapter = createTableAdapter(table("cursor"), page.context)!;
  assert.equal(adapter.host, "cursor");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["full_name", "email", "resume", "linkedin", "github"]);
  assert.equal(byLabel(fields, "Why Cursor?").kind, "long");
  const sf = byLabel(fields, "Are you in San Francisco?");
  assert.deepEqual([sf.kind, sf.options], ["select", ["Yes", "No"]]);
  // The name and email boxes are facts, never questions too.
  assert.equal(fields.filter(f => !f.fact && /^(Name|Email)$/.test(f.label)).length, 0);
  page.operation.start();
  assert.equal(await adapter.fill(sf, "No", null), true);
  page.operation.finish();
  assert.equal(adapter.current(sf), "No");
  assert.equal(adapter.submitButton()?.textContent, "Submit application");
  page.close();
});
