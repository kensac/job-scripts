import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Mechanize (`www.mechanize.work/apply/<role>/`): name,
// email, resume and the work authorization choice from the profile; the roles
// to apply for, the visa questions the page shows after a No, the GitHub
// username and any extra questions the page adds. The form posts with a
// script and moves to `/apply/confirmation/`, whose `div.confirmation` reads
// as submitted; the optional questions that page asks come only after a real
// submission, so they are not in the table.

const MECHANIZE = "https://www.mechanize.work/apply/software-engineer?role=junior";

test("Mechanize's table reads its facts and its questions", async () => {
  const page = jsdomPage(MECHANIZE, fixture("mechanize-software-engineer.html"));
  const adapter = createTableAdapter(table("mechanize"), page.context)!;
  assert.equal(adapter.host, "mechanize");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["full_name", "email", "resume", "work_authorized"]);
  const auth = fields.find(f => f.fact === "work_authorized")!;
  assert.deepEqual([auth.kind, auth.options, auth.required], ["select", ["Yes", "No"], true]);
  const roles = byLabel(fields, "Roles");
  assert.deepEqual([roles.kind, roles.required], ["multiselect", true]);
  assert.deepEqual(roles.options, ["Junior Software Engineer", "Software Engineer", "Senior Software Engineer", "Software Engineering Intern"]);
  const github = byLabel(fields, "What is your GitHub username?");
  assert.deepEqual([github.kind, github.required], ["text", false]);
  // The work authorization radios are the fact's, not a question of their own.
  assert.equal(fields.filter(f => f.label.startsWith("Are you currently authorized")).length, 0);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.operation.start();
  assert.equal(await adapter.fill(auth, "yes", null), true);
  assert.equal(await adapter.fill(roles, "Software Engineer", null), true);
  page.operation.finish();
  assert.equal((page.document.querySelector('input[name="work_auth"][value="yes"]') as HTMLInputElement).checked, true);
  assert.equal(adapter.current(auth), "Yes");
  assert.equal((page.document.querySelector('input[name="roles"][value="swe"]') as HTMLInputElement).checked, true);
  assert.equal(adapter.submitButton()?.id, "apply-submit");
  page.close();
});

test("Mechanize's confirmation page reads as a submitted application", () => {
  const page = jsdomPage("https://www.mechanize.work/apply/confirmation/", '<!doctype html><html><body><div class="confirmation"><h3>Application received</h3><p>Your application has been received.</p></div></body></html>');
  const adapter = createTableAdapter(table("mechanize"), page.context)!;
  assert.equal(adapter.submitted(), true);
  assert.equal(adapter.ready(), false);
  page.close();
});
