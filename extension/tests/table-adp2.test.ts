import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, byLabel } from "./table-helpers";

// What the table fills. ADP Workforce Now's recruitment pages
// (`workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=…&jobId=…`):
// name, email, phone, the address rows, city, state and postal code, the
// country, gender, ethnicity and race lists (each a combobox whose options
// open in a menu portal), the resume, the yes or no radios for age, work
// authorization and sponsorship, gender when it is asked as radios, and the
// veteran and disability radio groups. Every other row is a question by its
// own label: a text box, a select or a combobox.
//
// This table is a converted baseline, not yet checked against a live form:
// the guest apply sends a one-time verification code to the applicant's
// email before the form appears, so the form could not be seen. It was
// carried over once from the earlier extension table, as the sign-in-gated
// systems were. Not carried over: ticking the disability section's
// confirmation box before its radios, and the earlier table's value maps
// (radio values "Y", "N" and "D"; the radios are matched by their own
// words). The markup below is written from the table's own selectors; the
// first fill of a live form will fix the table.

const POSTING = "https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=39d5c23b-0fcd-48c2-93a0-f957c9e1d465&jobId=24744";

const radio = (value: string, label: string) => `<sdf-radio-button value="${value}" label="${label}"></sdf-radio-button>`;
const FORM = `<form>
  <input id="personalInfomationFirstName"><input id="personalInfomationLastName"><input id="personalInfomationEmail">
  <div class="mdf-validated-field"><label>Country</label><div role="combobox" aria-haspopup="listbox">Select</div></div>
  <div class="mdf-validated-field"><label>City</label><input type="text"></div>
  <div><div class="question-label-container"><label>Are you at least 18 years of age?</label></div>${radio("Yes", "Yes")}${radio("No", "No")}</div>
  <div><div class="question-label-container"><label>Will you require sponsorship?</label></div>${radio("Yes", "Yes")}${radio("No", "No")}</div>
  <sdf-radio-group label="Protected Veteran Status">${radio("Y", "I identify as a protected veteran")}${radio("N", "I am not a protected veteran")}${radio("D", "I do not wish to self-identify")}</sdf-radio-group>
  <div class="mdf-validated-field"><label>Desired salary</label><input type="text" name="salary"></div>
</form>
<div class="MDFSelectBox__menu-portal"><div role="option">Canada</div><div role="option">United States</div></div>`;

test("ADP Workforce Now's table reads its facts, its radio groups and its questions", async () => {
  const page = jsdomPage(POSTING, FORM);
  const adapter = createTableAdapter(table("adp2"), page.context)!;
  assert.equal(adapter.host, "adp2");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["first_name", "last_name", "email", "country", "city", "yes", "needs_sponsorship", "veteran"]);
  assert.equal(fields.find(f => f.fact === "country")!.kind, "select");
  const veteran = fields.find(f => f.fact === "veteran")!;
  assert.deepEqual(veteran.options, ["I identify as a protected veteran", "I am not a protected veteran", "I do not wish to self-identify"]);
  assert.equal(byLabel(fields, "Desired salary").kind, "text");
  // A fact's control is no question of its own.
  assert.equal(fields.filter(f => !f.fact && /City|Country/.test(f.label)).length, 0);
  page.operation.start();
  const options = page.document.querySelectorAll(".MDFSelectBox__menu-portal [role=option]");
  for (const option of options) option.addEventListener("click", () => option.parentElement!.remove());
  assert.equal(await adapter.fill(fields.find(f => f.fact === "country")!, "United States", null), true);
  page.operation.finish();
  page.close();
});
