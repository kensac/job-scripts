import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Recruitee (`<company>.recruitee.com/o/<slug>/c/new`,
// or the posting's Apply tab): full name, email, the phone (its country
// calling code list, then the number), the resume, the equal opportunity
// radios (gender, race, veteran, disability) and the privacy agreement,
// which a fill ticks. Every other row is a question by its own label: text,
// number and long answers, file questions, and each radio or checkbox
// fieldset by its legend (yes or no flags, single and multiple choices,
// preferred locations). The photo and the cover letter are left alone.

const GRIFFIN = "https://griffinfundinginc.recruitee.com/o/non-qm-product-trainer-instructional-designer/c/new";
const UNITY = "https://unitycommunications.recruitee.com/o/telecom-commissions-analyst/c/new";

test("Recruitee's table reads the contact rows and the equal opportunity radios", async () => {
  const page = jsdomPage(GRIFFIN, fixture("recruitee-griffin.html"));
  const adapter = createTableAdapter(table("recruitee"), page.context)!;
  assert.equal(adapter.host, "recruitee");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact),
    ["full_name", "email", "phone_country", "phone_digits", "resume", "gender", "ethnicity", "veteran"]);
  const referred = byLabel(fields, "Did someone refer you?");
  assert.deepEqual([referred.kind, referred.required], ["text", true]);
  // The required mark is not part of the question.
  assert.ok(!referred.label.endsWith("*"));
  const veteran = fields.find(f => f.fact === "veteran")!;
  assert.ok(veteran.options!.includes("I do not wish to identify at this time"));
  assert.equal(fields.filter(f => /cover letter/i.test(f.label)).length, 0);
  page.operation.start();
  assert.equal(await adapter.fill(veteran, "I do not wish to identify at this time", null), true);
  page.operation.finish();
  assert.equal(adapter.current(veteran), "I do not wish to identify at this time");
  page.close();
});

test("Recruitee's table reads each question fieldset by its own legend", async () => {
  const page = jsdomPage(UNITY, fixture("recruitee-unity.html"));
  const adapter = createTableAdapter(table("recruitee"), page.context)!;
  const fields = await adapter.read();
  // The section's own fieldset ("Questions") is no question.
  assert.equal(fields.filter(f => f.label === "Questions").length, 0);
  const employed = byLabel(fields, "Are you currently employed");
  assert.deepEqual([employed.kind, employed.required, employed.options], ["select", true, ["Yes", "No"]]);
  const start = byLabel(fields, "If selected, when would you be available to start");
  assert.equal(start.kind, "multiselect");
  assert.ok(start.options!.includes("Immediately"));
  assert.equal(byLabel(fields, "What are your annual gross salary expectations in USD?").kind, "text");
  assert.equal(byLabel(fields, "If you selected \"others\" above").required, false);
  assert.equal(byLabel(fields, "What is your preferred work location?").kind, "multiselect");
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.close();
});
