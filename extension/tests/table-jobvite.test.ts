import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Jobvite (`jobs.jobvite.com/<company>/job/<id>/apply`):
// the resume, the name, email, phone and address fields by the autocomplete
// Jobvite's own field template gives them (its ids change per posting), and
// every other field (text, lists, radio and checkbox choices, long text) as a
// question, across its steps. On the posting page the panel offers the Apply
// link.

const JOBVITE = "https://jobs.jobvite.com/aarete/job/okcGAfww/apply";

test("Jobvite's fields are facts by the autocomplete its template gives them, and the rest questions", async () => {
  const page = jsdomPage(JOBVITE, fixture("jobvite-application.html"));
  const adapter = createTableAdapter(table("jobvite"), page.context)!;
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact).sort(), ["city", "country", "email", "first_name", "last_name", "phone", "resume", "state"]);
  assert.deepEqual(fields.filter(f => !f.fact).map(f => `${f.label}: ${f.kind}${f.required ? " *" : ""}`), [
    "Preferred First Name: text",
    "Where did you hear about us?: select *",
    ".: select *",
    "Brief Note (Optional):: long",
  ]);
  assert.deepEqual(byLabel(fields, "Where did you hear").options, ["Company Website / Careers Page", "Job Posting (LinkedIn, Indeed, Handshake, etc.)", "Recruiter Outreach", "Employee Referral"]);
  assert.deepEqual(byLabel(fields, ".").options, ["I have read and accept the above.", "I DO NOT accept the above."]);
  const state = fields.find(f => f.fact === "state")!;
  assert.equal(adapter.current(state), "");
  page.operation.start();
  assert.equal(await adapter.fill(state, "NJ | New Jersey", null), true);
  assert.equal(await adapter.fill(byLabel(fields, "."), "I have read and accept the above.", null), true);
  page.operation.finish();
  assert.equal(adapter.current(state), "New Jersey");
  // Next until the last step, whose Send Application the page shows instead.
  assert.equal(adapter.nextButton!()?.getAttribute("aria-label"), "Next");
  page.close();
});
