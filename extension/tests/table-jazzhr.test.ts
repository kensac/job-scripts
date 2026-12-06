import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { detectReader } from "../runtime/detect";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. JazzHR (`<company>.applytojob.com/apply/<id>/<title>`,
// and the same form on an employer's own careers host, found by its form's
// marks): the personal details and address, the resume, the standard questions
// the profile answers (salary, start date, relocation), the employer's
// questions (lists, text and checkbox answers), and the self-identification
// lists, veteran and disability choices with the disability form's name and
// date. The table's `blank` names JazzHR's "No answer" options: a list still
// on one counts as unanswered, they are never offered as answers, and "Decline
// to answer" is picked only when the fill declines.

const ANALYTICA = "https://analyticallc.applytojob.com/apply/OWr5WSDl4b/Sr-Capture-Manager-DHS-DOJ-State";

const AMSIVE = "https://amsive.applytojob.com/apply/6KhPQix3OI/Manager-Measurement-CRO";

test("JazzHR's table reads its facts, its questionnaire and its self-identification choices", async () => {
  const page = jsdomPage(ANALYTICA, fixture("jazzhr-analyticallc.html"));
  const adapter = createTableAdapter(table("jazzhr"), page.context)!;
  assert.equal(adapter.host, "jazzhr");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact).sort(),
    ["address", "city", "email", "ethnicity", "first_name", "full_name", "gender", "last_name", "phone", "postal_code", "resume", "state", "today"]);
  const status = byLabel(fields, "What is your current work authorization status?");
  assert.deepEqual([status.kind, status.required], ["select", true]);
  assert.equal(byLabel(fields, "Target Salary").kind, "text");
  assert.equal(byLabel(fields, "What level of government security clearance").required, false);
  const ai = byLabel(fields, "Do you acknowledge and agree");
  assert.deepEqual([ai.kind, ai.options, ai.required], ["multiselect", ["Yes, I acknowledge and agree", "No, I do not agree"], true]);
  const veteran = byLabel(fields, "Veteran status");
  assert.equal(veteran.kind, "select");
  assert.ok(veteran.options.includes("I AM NOT A PROTECTED VETERAN"), veteran.options.join(" | "));
  const disability = byLabel(fields, "Voluntary Self-Identification of Disability");
  assert.ok(disability.options[1]!.startsWith("NO, I DO NOT HAVE A DISABILITY"), disability.options.join(" | "));
  // The resume's paste box and the address rows are the facts' own, not questions.
  for (const label of ["Resume", "Address"]) assert.equal(fields.filter(f => f.label.startsWith(label) && !f.fact).length, 0, label);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.close();
});

test("JazzHR's standard questions are the profile's facts where it has them", async () => {
  const page = jsdomPage(AMSIVE, fixture("jazzhr-amsive.html"));
  const adapter = createTableAdapter(table("jazzhr"), page.context)!;
  const fields = await adapter.read();
  for (const fact of ["desired_salary", "start_date", "willing_to_relocate", "consent"]) assert.ok(fields.some(f => f.fact === fact), fact);
  const relocate = fields.find(f => f.fact === "willing_to_relocate")!;
  // Every list opens on JazzHR's own "No answer" or "Decline to answer": not an answer yet, and never offered.
  const gender = fields.find(f => f.fact === "gender")!;
  assert.equal(adapter.current(relocate), "");
  assert.equal(adapter.current(gender), "");
  const question = fields.find(f => !f.fact && f.kind === "select")!;
  assert.ok(!question.options.some(o => /no answer/i.test(o)), question.options.join(" | "));
  page.operation.start();
  // Declining picks "Decline to answer" and reads back as answered.
  assert.equal(await adapter.fill(gender, "Decline to answer | I don't wish to answer", null), true);
  assert.equal(adapter.current(gender), "Decline to answer");
  assert.equal(await adapter.fill(relocate, "Yes", null), true);
  assert.equal(await adapter.fill(byLabel(fields, "Are you 18 years of age or older?"), "Yes", null), true);
  page.operation.finish();
  assert.equal((page.document.getElementById("resumator-relocate-value") as HTMLSelectElement).selectedOptions[0]!.text, "Yes");
  assert.equal((page.document.getElementById("resumator-over18-value") as HTMLSelectElement).selectedOptions[0]!.text, "Yes");
  assert.equal(adapter.current(relocate), "Yes");
  page.close();
});

test("a JazzHR form on the employer's own host is found by its marks", () => {
  const page = jsdomPage("https://careers.example.com/apply/OWr5WSDl4b/Analyst", fixture("jazzhr-analyticallc.html"));
  const jazz = table("jazzhr");
  assert.equal(detectReader([{ name: jazz.system, css: jazz.marks }], page.document), "jazzhr");
  assert.equal(createTableAdapter(jazz, page.context)?.host, "jazzhr");
  page.close();
});
