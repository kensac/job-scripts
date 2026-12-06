import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, byLabel } from "./table-helpers";

// What the table fills. Tesla's careers site (`www.tesla.com/careers/search/job/apply/<id>`):
// name, phone and its type, email, the resume, country, one profile link
// (the website), the sponsorship radios, the legal acknowledgment name and
// the disability form's name (the full name), and the equal opportunity
// lists (gender, veteran, race, disability). Every other row is a question
// by its own label: a select, a radio or checkbox group, or a text box.
//
// This table is a converted baseline, not yet checked against a live form:
// Tesla's site answers 403 to every machine and browser tried, so no form
// could be seen. It was carried over once from the earlier extension table,
// as the sign-in-gated systems were. Not carried over: setting the profile
// link's type to "portfolio" after its url, and the earlier table's value
// maps (the lists' and radios' own codes, such as "choose_not_to_disclose";
// the options are matched by their own words). The markup below is written
// from the table's own selectors; the first fill of a live form will fix
// the table.

const APPLY = "https://www.tesla.com/careers/search/job/apply/123456";

const FORM = `<div id="app"><form class="job-application-form">
  <div class="tds-form-item"><label>First Name</label><input name="personal.firstName"></div>
  <div class="tds-form-item"><label>Last Name</label><input name="personal.lastName"></div>
  <div class="tds-form-item"><label>Email</label><input name="personal.email"></div>
  <div class="tds-form-item"><label>Phone Type</label><select name="personal.phoneType"><option value="">Select</option><option value="mobile">Mobile</option><option value="home">Home</option></select></div>
  <div class="tds-form-item"><label>Resume</label><input type="file" name="personal.resume"></div>
  <div class="tds-form-item"><label>Sponsorship</label>
    <div><input type="radio" id="s1" name="legal.legalImmigrationSponsorship" value="yes"><label for="s1">Yes</label></div>
    <div><input type="radio" id="s2" name="legal.legalImmigrationSponsorship" value="no"><label for="s2">No</label></div></div>
  <div class="tds-form-item"><label>Have you worked at Tesla before?</label>
    <div class="tds-form-item"><select name="legal.formerEmployee"><option value="">Select</option><option value="yes">Yes</option><option value="no">No</option></select></div></div>
  <div class="tds-form-item"><label>Gender</label><select name="eeo.eeoGender"><option value="male">Male</option><option value="choose_not_to_disclose">I choose not to disclose</option></select></div>
  <button type="submit" data-action-type="submit">Submit</button>
</form></div>`;

test("Tesla's table reads its facts and its questions", async () => {
  const page = jsdomPage(APPLY, FORM);
  const adapter = createTableAdapter(table("tesla"), page.context)!;
  assert.equal(adapter.host, "tesla");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["first_name", "last_name", "email", "phone_type", "resume", "needs_sponsorship", "gender"]);
  const sponsorship = fields.find(f => f.fact === "needs_sponsorship")!;
  assert.deepEqual(sponsorship.options, ["Yes", "No"]);
  // A form item inside another is read once, as the outer one's question.
  const former = byLabel(fields, "Have you worked at Tesla before?");
  assert.deepEqual([former.kind, former.options], ["select", ["Yes", "No"]]);
  assert.equal(fields.filter(f => !f.fact).length, 1);
  page.operation.start();
  assert.equal(await adapter.fill(sponsorship, "No", null), true);
  assert.equal(await adapter.fill(fields.find(f => f.fact === "phone_type")!, "Mobile", null), true);
  page.operation.finish();
  assert.equal(adapter.current(sponsorship), "No");
  assert.equal(adapter.submitButton()?.getAttribute("data-action-type"), "submit");
  page.close();
});
