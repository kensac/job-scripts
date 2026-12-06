import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, byLabel } from "./table-helpers";

// What the table fills. ADP's recruiting sites (`recruiting.adp.com/srccar/public/*`,
// a Dojo form, and `myjobs.adp.com/<site>/cx/*`, built from `sdf-` web
// components): name, email, phone and its type, country, state, city, the
// address rows, the resume, work authorization, sponsorship, the age
// question, the highest degree, the equal opportunity answers (Dojo lists
// or radios), and the employer and education sections. Every other row is a
// question by its own label: a Dojo list, a radio or checkbox group, a text
// box, or an `sdf-` box or radio group.
//
// This table is a converted baseline, not yet checked against a live form:
// applying needs a sign-in, and the host answered 502 when its form was
// sought. It was carried over once from the earlier extension table, as the
// other sign-in-gated systems were. Not carried over: the steps that wait
// out a state list's "Please wait", the employer section's location and
// dates, "currently working" and the education "graduated" list (each a
// value the format has no word for), switching to an entry's tab, and the
// cap on how many entries a fill adds. The markup below is written from the
// table's own selectors; the first fill of a live form will fix the table.

const DOJO = "https://recruiting.adp.com/srccar/public/RTI.home?c=1&d=ExternalCareerSite";
const CX = "https://myjobs.adp.com/example/cx/job-details?reqId=1";

const DOJO_FORM = `<div id="theViewNode">
  <input name="firstName_1" aria-label="First Name"><input name="lastName_1" aria-label="Last Name"><input name="emailAddress_1" aria-label="Email">
  <div class="elements"><div class="element"><label>Country</label><table class="dijitSelect" aria-label="Country"><tr><td><span class="dijitSelectLabel">Please Specify</span></td></tr></table></div></div>
  <div class="appPanel questionRow"><div class="element"><label><div>Are you legally authorized to work in the US?</div></label>
    <label><input type="radio" name="auth" value="1"><span>Yes</span></label><label><input type="radio" name="auth" value="0"><span>No</span></label></div></div>
  <div class="appPanel questionRow"><div class="element"><label><div>Tell us about yourself</div></label><textarea name="about"></textarea></div></div>
  <label for="eeoGender_00001000">Male</label><input type="radio" id="eeoGender_00001000" name="eeoGender">
  <label for="eeoGender_00002000">Female</label><input type="radio" id="eeoGender_00002000" name="eeoGender">
</div>
<div class="dijitPopup dijitMenuPopup" style="visibility: visible"><table><tr><td class="dijitMenuItemLabel">Please Specify</td></tr><tr><td class="dijitMenuItemLabel">Canada</td></tr><tr><td class="dijitMenuItemLabel">United States</td></tr></table></div>`;

const sdfInput = (name: string, label: string) =>
  `<adp-form-group data-name="${name}"><label>${label}</label><sdf-input><template shadowrootmode="open"><div><input></div></template></sdf-input></adp-form-group>`;
const CX_FORM = `<cx-root>
  ${sdfInput("firstName", "First Name")}${sdfInput("lastName", "Last Name")}${sdfInput("emailAddress", "Email")}${sdfInput("address1", "Address")}${sdfInput("zip", "Zip")}
  ${sdfInput("favoriteColor", "Favorite color")}
</cx-root>`;

test("ADP's table reads the Dojo form's facts, lists, radios and questions", async () => {
  const page = jsdomPage(DOJO, DOJO_FORM);
  const adapter = createTableAdapter(table("adp"), page.context)!;
  assert.equal(adapter.host, "adp");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["first_name", "last_name", "email", "country", "work_authorized", "gender"]);
  const country = fields.find(f => f.fact === "country")!;
  assert.equal(country.kind, "select");
  // A pick shows in the list's label and closes the popup, as Dojo's does.
  const popup = page.document.querySelector(".dijitPopup")!;
  for (const option of popup.querySelectorAll("td")) option.addEventListener("click", () => {
    page.document.querySelector(".dijitSelectLabel")!.textContent = option.textContent;
    popup.remove();
  });
  // The Dojo list's "Please Specify" is its placeholder, not an answer.
  assert.equal(adapter.current(country), "");
  const auth = fields.find(f => f.fact === "work_authorized")!;
  assert.deepEqual(auth.options, ["Yes", "No"]);
  assert.deepEqual(fields.find(f => f.fact === "gender")!.options, ["Male", "Female"]);
  assert.equal(byLabel(fields, "Tell us about yourself").kind, "long");
  page.operation.start();
  assert.equal(await adapter.fill(auth, "Yes", null), true);
  assert.equal(await adapter.fill(country, "United States", null), true);
  page.operation.finish();
  assert.equal(adapter.current(auth), "Yes");
  assert.equal(adapter.current(country), "United States");
  page.close();
});

test("ADP's table reads the web-component form through its shadow roots", async () => {
  const page = jsdomPage(CX, CX_FORM);
  const adapter = createTableAdapter(table("adp"), page.context)!;
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["first_name", "last_name", "email", "address", "postal_code"]);
  const color = byLabel(fields, "Favorite color");
  assert.equal(color.kind, "text");
  page.operation.start();
  assert.equal(await adapter.fill(fields.find(f => f.fact === "first_name")!, "Ada", null), true);
  page.operation.finish();
  const input = page.document.querySelector('adp-form-group[data-name="firstName"] sdf-input')!.shadowRoot!.querySelector("input")!;
  assert.equal(input.value, "Ada");
  page.close();
});
