import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { detectReader } from "../runtime/detect";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Breezy HR (`<company>.breezy.hr/p/<id>-<title>/apply`,
// one form whose sections the page shows one at a time on Continue, or all at
// once): the resume, which Breezy reads itself and answers with one editor
// per role and school it found; name, email, phone with its SMS consent,
// address and desired salary; the roles and schools, filling the editors the
// page opened and adding the ones it missed; the preferred location, summary
// and cover letter; the employer's questions (lists, text, radio and checkbox
// answers); the EEO choices; and the GDPR and CCPA consent boxes. Breezy draws
// a list with Angular's placeholder option ("? undefined:undefined ?"), named
// by the table's `blank`: never offered, never read as an answer. The form
// carries its questionnaire controller only when it has questions, so the
// table finds it by the resume input inside it.

const VETSEZ = "https://vetsez.breezy.hr/p/4ae28ee8143c01-director-of-ai-automation-remote-opportunitiy/apply";

const AEROSEAL = "https://aeroseal.breezy.hr/p/df595f12eff6-lead-field-technician-in-training-lakewood/apply";

test("Breezy HR's table reads its facts, its questionnaire and its EEO choices", async () => {
  const page = jsdomPage(VETSEZ, fixture("breezyhr-vetsez.html"));
  const adapter = createTableAdapter(table("breezyhr"), page.context)!;
  assert.equal(adapter.host, "breezyhr");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact).sort(),
    ["consent", "consent", "email", "ethnicity", "full_name", "gender", "phone", "resume", "veteran"]);
  const sponsorship = byLabel(fields, "Will you now or in the future require visa sponsorship");
  assert.deepEqual([sponsorship.kind, sponsorship.required, sponsorship.options], ["select", true, ["Yes", "No"]]);
  assert.equal(adapter.current(sponsorship), "");
  assert.deepEqual([byLabel(fields, "LinkedIn/Social Profile Link").kind, byLabel(fields, "LinkedIn/Social Profile Link").required], ["text", true]);
  assert.ok(fields.find(f => f.fact === "veteran")!.options.includes("I AM NOT A PROTECTED VETERAN"));
  assert.deepEqual(fields.find(f => f.fact === "gender")!.options, ["Male", "Female", "I don't wish to answer"]);
  // The CCPA box is required; the SMS one is not.
  assert.deepEqual(fields.filter(f => f.fact === "consent").map(f => f.required), [false, true]);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.operation.start();
  assert.equal(await adapter.fill(sponsorship, "No", null), true);
  assert.equal(await adapter.fill(fields.find(f => f.fact === "gender")!, "I don't wish to answer", null), true);
  page.operation.finish();
  assert.equal(adapter.current(sponsorship), "No");
  assert.equal(adapter.current(fields.find(f => f.fact === "gender")!), "I don't wish to answer");
  page.close();
});

test("Breezy HR's editors from its reading of the resume are filled from the profile", async () => {
  const page = jsdomPage(AEROSEAL, fixture("breezyhr-aeroseal.html"));
  const doc = page.document;
  const adds = { position: 0, school: 0 };
  doc.querySelector('a[ng-click*="addPosition()"]')!.addEventListener("click", () => adds.position++);
  doc.querySelector('a[ng-click*="addEducation()"]')!.addEventListener("click", () => adds.school++);
  page.context.profile = {
    experience: [
      { company: "Example Corp", title: "Software Engineer", start: "2022-01", description: "Built internal tools." },
      { company: "Sample Analytics LLC", title: "Data Analyst Intern", start: "2021-05", end: "2021-08" },
    ],
    education: [{ school: "State University", field: "Computer Science", start: "2017-09", end: "2021-05" }],
  };
  const adapter = createTableAdapter(table("breezyhr"), page.context)!;
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact).sort(), ["address", "consent", "consent", "education", "email", "experience", "full_name", "phone", "resume"]);
  page.operation.start();
  assert.equal(await adapter.fill(fields.find(f => f.fact === "experience")!, "2 entries", null), true);
  assert.equal(await adapter.fill(fields.find(f => f.fact === "education")!, "1 entry", null), true);
  page.operation.finish();
  const value = (row: Element, model: string) => (row.querySelector(`[ng-model="${model}"]`) as HTMLInputElement).value;
  const roles = [...doc.querySelectorAll('li.experience[ng-repeat^="candidatePosition "]')];
  assert.deepEqual(roles.map(r => [value(r, "candidatePosition.company_name"), value(r, "candidatePosition.title"), value(r, "candidatePosition.date_start")]),
    [["Example Corp", "Software Engineer", "2022-01-01"], ["Sample Analytics LLC", "Data Analyst Intern", "2021-05-01"]]);
  const school = doc.querySelector('li.experience[ng-repeat^="candidateSchool "]')!;
  assert.deepEqual([value(school, "candidateSchool.school_name"), value(school, "candidateSchool.date_end")], ["State University", "2021-05-01"]);
  assert.deepEqual(adds, { position: 0, school: 0 });
  page.close();
});

test("a Breezy HR form without questions is found by its marks", () => {
  const page = jsdomPage(AEROSEAL, fixture("breezyhr-aeroseal.html"));
  const breezy = table("breezyhr");
  assert.equal(page.document.querySelector("form[ng-controller]"), null);
  assert.equal(detectReader([{ name: breezy.system, css: breezy.marks }], page.document), "breezyhr");
  page.close();
});
