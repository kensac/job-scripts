import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Eightfold (`<employer>.eightfold.ai/careers/apply?pid=<id>`,
// and the same app on an employer's own domain, career.mlp.com or
// portal.careers.hsbc.com, which its marks find: the page's `#pcsx-data` or
// `#smartApplyData` with a script from static.vscdn.net). Only some employers
// take an application without an account: Albemarle, Millennium and others
// draw the form straight away, while most (Qualcomm, Starbucks, Northrop
// Grumman, Microsoft and the rest) ask the candidate to sign in first, and
// HSBC's Apply now opens its own SuccessFactors form, so for those the panel
// has nothing to fill until the candidate is through. On the open forms the
// table fills the resume, the contact rows (email, names, the dialing code
// list, the phone number, the country list from Contact Information or from
// Application questions, the city), the LinkedIn box, the self-identification
// rows where the employer uses Eightfold's own Self_ID section, and ticks the
// terms and the privacy policy acknowledgement. Every other row is a question
// by its own label: the employer's lists, its multiple choice boxes, its text
// rows. The lists draw their options only once open.

const APPLY = "https://albemarle.eightfold.ai/careers/apply?pid=1099557187732";

test("Eightfold's table reads Albemarle's open form", async () => {
  const page = jsdomPage(APPLY, fixture("eightfold-albemarle.html"));
  const adapter = createTableAdapter(table("eightfold"), page.context)!;
  assert.equal(adapter.host, "eightfold");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact),
    ["resume", "first_name", "last_name", "email", "phone_country", "phone_digits", "country", "consent"]);
  for (const fact of ["phone_country", "country"]) assert.equal(fields.find(f => f.fact === fact)!.kind, "select", fact);
  assert.equal(fields.find(f => f.fact === "consent")!.kind, "yesno");
  assert.deepEqual([byLabel(fields, "Are you at least 18 years of age?").kind, byLabel(fields, "How did you hear about us?").kind], ["select", "select"]);
  assert.equal(byLabel(fields, "What salary range do you seek").kind, "text");
  const ties = byLabel(fields, "Do any of the following apply to you");
  assert.equal(ties.kind, "multiselect");
  assert.ok(ties.options.includes("None of the above"), ties.options.join(" | "));
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  assert.equal(adapter.submitButton()?.getAttribute("data-test-id"), "submitApplicationButton");
  page.close();
});

test("Eightfold's posting page offers its Apply now and is not the form", () => {
  const page = jsdomPage("https://albemarle.eightfold.ai/careers/job/1099557187732", '<!doctype html><html><body><h1>Corporate Development Manager</h1><button role="link" data-test-id="apply-button">Apply now</button></body></html>');
  const adapter = createTableAdapter(table("eightfold"), page.context)!;
  assert.equal(adapter.ready(), false);
  assert.equal(adapter.applyButton!()?.getAttribute("data-test-id"), "apply-button");
  page.close();
});
