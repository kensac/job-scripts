import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Rippling (`ats.rippling.com/<board>/jobs/<id>`, the
// form at `.../apply?step=application`, which the posting's Apply now opens):
// the resume (read back from the chip the page draws once it took the file,
// as the page empties its input), first and last name, email, current
// company, phone (the page keeps its own +1 dialing code), location from the
// list that searches as one types, LinkedIn, and the gender, Hispanic/Latino
// and veteran lists, buttons that show "Select..." until something is picked
// (the picker's `empty`). Their spellings differ from the profile's ("Choose
// not to disclose"), so a decline is chosen among the options the list showed,
// after the fill opened it.
// The text-message opt-in is consent. Every other question is read by its own
// label: pronouns and race (lists), the cover letter, and the employer's
// questions, whose choices are drawn as role="radio" and named by
// aria-labelledby.

const GUARANTORS = "https://ats.rippling.com/theguarantors-open-positions/jobs/f0fe2fab-e8d5-45af-974b-27f164e8426d/apply?step=application";

test("Rippling's table reads its facts, its lists and the employer's questions", async () => {
  const page = jsdomPage(GUARANTORS, fixture("rippling-application.html"));
  const adapter = createTableAdapter(table("rippling"), page.context)!;
  assert.equal(adapter.host, "rippling");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact).sort(),
    ["consent", "email", "first_name", "gender", "hispanic", "last_name", "linkedin", "location", "phone", "resume", "veteran"]);
  assert.deepEqual(fields.find(f => f.fact === "consent")!.options,
    ["Yes - I consent to receiving text messages", "No - I do not consent to receiving text messages"]);
  assert.deepEqual(byLabel(fields, "Will you now or in the future require visa sponsorship?").options,
    ["No", "Yes, I require sponsorship now", "Yes, I will require sponsorship in the future"]);
  const salary = byLabel(fields, "What is your requested base salary?");
  assert.deepEqual([salary.kind, salary.required], ["text", true]);
  for (const label of ["Pronouns", "Please identify your race"]) assert.equal(byLabel(fields, label).kind, "select", label);
  assert.equal(byLabel(fields, "Cover letter").kind, "file");
  // The phone's dialing code is the page's, not a question.
  assert.equal(fields.filter(f => f.label === "Phone number").length, 1);
  // A list still showing "Select..." holds no answer.
  assert.equal(adapter.current(fields.find(f => f.fact === "gender")!), "");
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.close();
});

test("Rippling's choices drawn as role=radio take a click and read back by their own labels", async () => {
  const page = jsdomPage(GUARANTORS, fixture("rippling-application.html"));
  // The page's own handler: a click checks the radio and unchecks its group.
  page.document.addEventListener("click", (event) => {
    const radio = (event.target as Element).closest('[role="radio"]');
    if (!radio) return;
    for (const other of radio.closest('[role="radiogroup"]')!.querySelectorAll('[role="radio"]')) other.setAttribute("aria-checked", String(other === radio));
  });
  const adapter = createTableAdapter(table("rippling"), page.context)!;
  const fields = await adapter.read();
  const sponsorship = byLabel(fields, "Will you now or in the future require visa sponsorship?");
  const consent = fields.find(f => f.fact === "consent")!;
  page.operation.start();
  assert.equal(await adapter.fill(sponsorship, "No", null), true);
  assert.equal(await adapter.fill(consent, "Yes | I agree | I accept | I acknowledge | I consent | I confirm | I certify", null), true);
  page.operation.finish();
  assert.equal(adapter.current(sponsorship), "No");
  assert.equal(adapter.current(consent), "Yes - I consent to receiving text messages");
  page.close();
});
