import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture } from "./table-helpers";

// What the table fills. Waymo (careers.withwaymo.com/jobs/<title>, its form
// on the posting page): first and last name, email, phone, resume, LinkedIn,
// website, the legal name, location (typed, as the page's place list takes
// it) and the certification box, ticked. The education entry takes the
// school, degree and discipline from lists that search as one types, each
// shown as an item once picked (the entry field's `shown`), and month and
// year boxes for each date. Every other question is read by its own label:
// the lists, the race checkboxes, the cover letter and the talent community
// box, left for the person.

test("Waymo's table reads its facts, its education entry and its questions from the form on the posting", async () => {
  const page = jsdomPage("https://careers.withwaymo.com/jobs/2027-summer-intern-phd-research-multimodal-llm-mountain-view-california-united-states", fixture("waymo-application.html"));
  const adapter = createTableAdapter(table("waymo"), page.context)!;
  const fields = await adapter.read();
  const facts = fields.filter(f => f.fact).map(f => f.fact);
  assert.deepEqual(facts, ["first_name", "last_name", "email", "phone", "resume", "website", "linkedin", "full_name", "location", "education", "consent"]);
  const label = (text: string) => fields.find(f => f.label.includes(text))!;
  assert.equal(label("Do you require work authorization").kind, "select");
  assert.equal(label("Do you require work authorization").required, true);
  assert.deepEqual(label("race / ethnic group").options.slice(0, 2), ["I don't wish to answer", "White (Not of Hispanic Origin)"]);
  assert.equal(label("race / ethnic group").kind, "multiselect");
  assert.equal(label("join the talent community").kind, "yesno");
  assert.equal(label("Cover Letter").kind, "file");
  page.close();
});
