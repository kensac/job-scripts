import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { detectReader } from "../runtime/detect";
import type { FormField } from "../adapters/types";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Workable
// (`apply.workable.com/<company>/j/<id>/apply/`): text, phone, file, radio and
// checkbox questions, the lists that open on click, and the education and
// experience editors, one profile row per entry. Open the Application tab
// first: its link moves to another page, which would end a fill.

// apply.workable.com/new-flyer/j/49F002D7B3/apply/ as served on 2026-12-05,
// with Add pressed on Education and Experience so each shows its editor.
const NEW_FLYER = "https://apply.workable.com/new-flyer/j/49F002D7B3/apply/";

const workablePage = () => jsdomPage(NEW_FLYER, `<!doctype html><html><body>${fixture("workable-new-flyer.html")}</body></html>`);

test("Workable's table reads its facts, its entry sections and its custom questions", async () => {
  const page = workablePage();
  const adapter = createTableAdapter(table("workable"), page.context)!;
  assert.equal(adapter.host, "workable");
  assert.equal(adapter.ready(), true);
  const fields = await adapter.read();
  const facts = fields.filter(f => f.fact).map(f => f.fact);
  assert.deepEqual(facts.sort(), ["education", "email", "experience", "first_name", "last_name", "location", "phone", "resume"]);
  const adult = byLabel(fields, "Are you at least 17 years of age?");
  assert.deepEqual([adult.kind, adult.options, adult.required], ["select", ["YES", "NO"], true]);
  const shifts = byLabel(fields, "Work Shift Preference");
  assert.equal(shifts.kind, "multiselect");
  assert.ok(shifts.options.length > 1);
  assert.equal(byLabel(fields, "Cover letter").kind, "long");
  assert.equal(byLabel(fields, "Headline").kind, "text");
  // An entry editor's inputs belong to the entry, not to the questions.
  for (const label of ["School", "Title", "Industry", "Start date"]) assert.equal(fields.find(f => f.label === label), undefined, label);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.close();
});

test("Workable's table types a fact, checks a choice, and fills an entry from a profile row", async () => {
  const page = workablePage();
  page.context.profile = { education: [{ school: "State University", degree: "BS", field: "Physics", start: "2018-09", end: "2022-05" }] };
  const adapter = createTableAdapter(table("workable"), page.context)!;
  const fields = await adapter.read();
  // Workable closes an entry's editor when its Update button saves it.
  let saved = 0;
  for (const save of page.document.querySelectorAll('[data-ui="education"] button[data-ui="save-section"]')) save.addEventListener("click", () => { saved++; save.remove(); });
  page.operation.start();
  const first = fields.find(f => f.fact === "first_name")!;
  assert.equal(await adapter.fill(first, "Alex", null), true);
  assert.equal(adapter.current(first), "Alex");
  const adult = byLabel(fields, "Are you at least 17 years of age?");
  assert.equal(await adapter.fill(adult, "Yes", null), true);
  assert.equal(adapter.current(adult), "YES");
  const shifts = byLabel(fields, "Work Shift Preference");
  const [one, two] = shifts.options;
  assert.equal(await adapter.fill(shifts, `${one} | ${two}`, null), true);
  assert.equal(adapter.current(shifts), `${one} | ${two}`);
  assert.equal(await adapter.fill(fields.find(f => f.fact === "education")!, "1 entries", null), true);
  const editor = page.document.querySelector('[data-ui="education"] li')!;
  const value = (name: string) => (editor.querySelector(`[name="${name}"]`) as HTMLInputElement).value;
  assert.deepEqual([value("school"), value("degree"), value("field_of_study"), value("start_date"), value("end_date")], ["State University", "BS", "Physics", "09/2018", "05/2022"]);
  assert.equal(saved, 1);
  page.operation.finish();
  page.close();
});

// apply.workable.com/saalex/j/B6E4163A46/apply/ as served on 2026-12-05,
// its State list open (its options cut to the first three).
test("Workable's list question opens its list and clicks the option the value names", async () => {
  const page = jsdomPage("https://apply.workable.com/saalex/j/B6E4163A46/apply/", `<!doctype html><html><body>${fixture("workable-saalex-picker-open.html")}</body></html>`);
  const adapter = createTableAdapter(table("workable"), page.context)!;
  const fields = await adapter.read();
  const state = byLabel(fields, "State");
  assert.equal(state.kind, "select");
  const options = [...page.document.querySelectorAll('[data-ui="CA_49611"] li[role="option"]')];
  assert.ok(options.length > 1);
  const want = options[1]!.textContent!.trim();
  const clicked: string[] = [];
  for (const o of options) o.addEventListener("click", () => clicked.push(o.textContent!.trim()));
  page.operation.start();
  assert.equal(await adapter.fill(state, want, null), true);
  assert.deepEqual(clicked, [want]);
  // No option matches: the options on offer go back for the model to choose.
  assert.equal(await adapter.fill(state, "Atlantis", null), false);
  assert.ok((state as FormField & { _seen?: string[] })._seen!.includes(want));
  page.operation.finish();
  page.close();
});

// Workable's Apply link moves to another url, which would end a fill, so
// the reader waits on the posting page for the form the link leads to.
test("Workable's table waits for its form on the posting page and sees its confirmation", async () => {
  const posting = jsdomPage("https://apply.workable.com/coldquanta/j/0580AA6210/", '<!doctype html><html><body><a data-ui="apply-button" href="/coldquanta/j/0580AA6210/apply/">Apply for this job</a></body></html>');
  const adapter = createTableAdapter(table("workable"), posting.context)!;
  assert.equal(adapter.ready(), false);
  assert.equal(adapter.submitted(), false);
  posting.close();
  const done = jsdomPage(NEW_FLYER, "<!doctype html><html><body><h2>Thank you!</h2><p>Your application has been submitted successfully.</p></body></html>");
  assert.equal(createTableAdapter(table("workable"), done.context)!.submitted(), true);
  done.close();
});

// apply.belmond.com/_/j/2ED27F90DC/apply on 2026-12-05: Workable's own page
// on the employer's domain, which says so in its head.
test("Workable's form on an employer's domain is found by its marks", async () => {
  const head = '<meta name="domain" content="workable.com"><meta name="hasCustomDomain" content="true">';
  const tables = [table("workable")].map(t => ({ name: t.system, css: t.marks }));
  const form = jsdomPage("https://apply.belmond.com/_/j/2ED27F90DC/apply", `<!doctype html><html><head>${head}</head><body>${fixture("workable-new-flyer.html")}</body></html>`);
  assert.equal(detectReader(tables, form.document), "workable");
  assert.equal(createTableAdapter(table("workable"), form.context)?.host, "workable");
  form.close();
  const posting = jsdomPage("https://apply.belmond.com/_/j/2ED27F90DC", `<!doctype html><html><head>${head}</head><body><a data-ui="apply-button" href="/_/j/2ED27F90DC/apply">Apply for this job</a></body></html>`);
  assert.equal(detectReader(tables, posting.document), "workable");
  posting.close();
  const other = jsdomPage("https://careers.example.com/apply", `<!doctype html><html><head></head><body>${fixture("workable-new-flyer.html")}</body></html>`);
  assert.equal(detectReader(tables, other.document), null);
  other.close();
});
