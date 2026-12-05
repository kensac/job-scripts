import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { jsdomPage } from "./jsdom-page";
import { createTableAdapter, formatDate, matchOption, rowValue } from "../adapters/table.js";
import { tableProblems } from "../adapters/table-format.js";
import { detectReader } from "../runtime/detect";
import type { FormField } from "../adapters/types";

const root = fileURLToPath(new URL("../", import.meta.url));
const tableFiles = readdirSync(path.join(root, "adapters/tables")).filter(f => f.endsWith(".json"));
const table = (system: string) => JSON.parse(readFileSync(path.join(root, "adapters/tables", `${system}.json`), "utf8"));
const fixture = (name: string) => readFileSync(path.join(root, "tests/fixtures", name), "utf8");

test("every bundled form table is one the reader can run, filed under its own system", () => {
  assert.ok(tableFiles.length > 0);
  const hosts = Object.keys(JSON.parse(readFileSync(path.join(root, "adapters/hosts.json"), "utf8")));
  for (const file of tableFiles) {
    const t = JSON.parse(readFileSync(path.join(root, "adapters/tables", file), "utf8"));
    assert.deepEqual(tableProblems(t), [], file);
    assert.equal(file, `${t.system}.json`);
    assert.ok(!hosts.includes(t.system), `${t.system} also has a handwritten reader`);
  }
});

test("the format refuses a table that names a fill method or an unknown row key", () => {
  const base = { system: "x", label: "X", pages: ["https://x.example/*"], facts: [], done: ["#ok"] };
  assert.deepEqual(tableProblems(base), []);
  assert.ok(tableProblems({ ...base, method: "click" }).some(p => p.includes("unknown key method")));
  assert.ok(tableProblems({ ...base, entries: [{ fact: "education", list: "li", add: "button", fields: { university: "input" } }] }).length);
  assert.ok(tableProblems({ ...base, pages: ["http://x.example/*"] }).length);
  assert.ok(tableProblems({ ...base, entries: [{ fact: "education", list: "li", add: "b", fields: { start: { control: "input", date: "dd.mm" } } }] }).length);
  assert.ok(tableProblems({ ...base, questions: [{ box: "div", label: "span", control: "input", method: "click" }] }).some(p => p.includes("unknown key method")));
  assert.ok(tableProblems({ ...base, questions: [{ box: "div", label: "span", choices: "input", choise_label: "span" }] }).length);
});

test("dates take the table's format, and an ongoing entry has no end", () => {
  assert.equal(formatDate("MM/YYYY", "2021-09"), "09/2021");
  assert.equal(formatDate("MMMM YYYY", "2021-09-14"), "September 2021");
  assert.equal(formatDate("M/D/YY", "2021-09-04"), "9/4/21");
  assert.equal(formatDate("MM/YYYY", "soon"), null);
  // As people write them on the profile.
  assert.equal(formatDate("MM/YYYY", "August 2022"), "08/2022");
  assert.equal(formatDate("MM/YYYY", "Aug 2022"), "08/2022");
  assert.equal(formatDate("MM/YYYY", "8/2022"), "08/2022");
  assert.equal(formatDate("MMM YYYY", "2022"), "Jan 2022");
  assert.equal(formatDate("MM/DD/YYYY", "08/15/2022"), "08/15/2022");
  assert.equal(rowValue("end", { end: "2024-05", current: true }, { control: "x", date: "MM/YYYY" }), null);
  assert.equal(rowValue("current", { current: true }, "x"), "true");
  assert.equal(rowValue("current", { current: false }, "x"), null);
  assert.equal(rowValue("school", { school: "State University" }, "x"), "State University");
});

test("an option matches by its text, then by a prefix, then by all its words", () => {
  const options = ["No", "Not applicable", "Yes, I am", "Bachelor of Science (BS)"];
  const text = (o: string) => o;
  assert.equal(matchOption(options, "no", text), "No");
  assert.equal(matchOption(options, "Yes", text), "Yes, I am");
  assert.equal(matchOption(options, "science bachelor", text), "Bachelor of Science (BS)");
  assert.equal(matchOption(options, "Maybe", text), null);
  // A shorter option that the value merely begins with is not the value.
  assert.equal(matchOption(["No", "Prefer not to say", "Non-binary"], "Nonbinary", text), null);
  assert.equal(matchOption(["India", "Indonesia"], "Indiana", text), null);
  assert.equal(matchOption(["Yesterday", "Yes, I am", "Yes"], "yes", text), "Yes");
  assert.equal(matchOption(["Yesterday", "Yes, I am willing"], "yes", text), "Yes, I am willing");
});

// apply.workable.com/new-flyer/j/49F002D7B3/apply/ as served on 2026-12-05,
// with Add pressed on Education and Experience so each shows its editor.
const NEW_FLYER = "https://apply.workable.com/new-flyer/j/49F002D7B3/apply/";
const workablePage = () => jsdomPage(NEW_FLYER, `<!doctype html><html><body>${fixture("workable-new-flyer.html")}</body></html>`);
const byLabel = (fields: FormField[], start: string) => fields.find(f => f.label.startsWith(start))!;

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

// Seen on new-flyer's form on 2026-12-05: Add opens the new editor above the
// entries already saved, and Update turns the editor into a summary.
test("each profile row fills the entry its add created, wherever the page puts it", async () => {
  const entries = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [], done: ["#ok"],
    entries: [{ fact: "experience", list: "#jobs > li", add: "#add", save: "button.save", fields: { company: "input.company", title: "input.title" } }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><button id="add">Add</button><ul id="jobs"></ul></body></html>');
  const list = page.document.getElementById("jobs")!;
  page.document.getElementById("add")!.addEventListener("click", () => {
    const li = page.document.createElement("li");
    li.innerHTML = '<input class="title"><input class="company"><button class="save">Update</button>';
    li.querySelector("button")!.addEventListener("click", () => {
      li.textContent = `${(li.querySelector(".title") as HTMLInputElement).value} at ${(li.querySelector(".company") as HTMLInputElement).value}`;
    });
    list.prepend(li);
  });
  page.context.profile = { experience: [{ company: "Acme", title: "Engineer" }, { company: "Globex", title: "Analyst" }] };
  const adapter = createTableAdapter(entries, page.context)!;
  const [field] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(field!, "2 entries", null), true);
  page.operation.finish();
  assert.deepEqual([...list.children].map(li => li.textContent), ["Analyst at Globex", "Engineer at Acme"]);
  assert.equal(adapter.current(field!), "2 entries");
  page.close();
});

test("a single box is a yes or no, a select takes any alternative, and an entry already listed is left alone", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], done: ["#ok"],
    facts: [{ fact: "degree", control: "select#degree" }],
    questions: [{ box: "div.q", label: "label", control: "input, select" }],
    entries: [{ fact: "education", list: "#schools > li", add: "#add", fields: { school: "input.school" } }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body>' +
    '<select id="degree"><option value="">Select</option><option value="b">Bachelor of Science</option></select>' +
    '<div class="q"><label for="news">Email me about new jobs</label><input type="checkbox" id="news" name="news"></div>' +
    '<ul id="schools"><li>State University, 2022</li></ul><button id="add">Add</button></body></html>');
  let added = 0;
  page.document.getElementById("add")!.addEventListener("click", () => added++);
  page.context.profile = { education: [{ school: "State University" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const fields = await adapter.read();
  const news = byLabel(fields, "Email me about new jobs");
  assert.equal(news.kind, "yesno");
  page.operation.start();
  assert.equal(await adapter.fill(news, "Yes", null), true);
  assert.equal(adapter.current(news), "Yes");
  assert.equal(await adapter.fill(news, "No", null), true);
  assert.equal(adapter.current(news), "");
  const degree = fields.find(f => f.fact === "degree")!;
  assert.equal(await adapter.fill(degree, "BS | Bachelor of Science", null), true);
  assert.equal(adapter.current(degree), "Bachelor of Science");
  // The page lists the profile's only school already: nothing is added or written.
  assert.equal(await adapter.fill(fields.find(f => f.fact === "education")!, "1 entries", null), false);
  assert.equal(added, 0);
  page.operation.finish();
  page.close();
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

test("a mark may step into a shadow root, on the employer's page as in the reader", () => {
  const page = jsdomPage("https://careers.employer.example/apply", "<!doctype html><html><body><acme-apply></acme-apply></body></html>");
  page.document.querySelector("acme-apply")!.attachShadow({ mode: "open" }).innerHTML = '<form id="apply"></form>';
  assert.equal(detectReader([{ name: "acme", css: [["acme-apply >>> form#apply"]] }], page.document), "acme");
  page.close();
});

test("a table runs elsewhere only on a page carrying its marks", () => {
  const marked = { system: "acme", label: "Acme", pages: ["https://acme.example/*"], marks: [["meta[name=\"acme-portal\"]", "#acme-form"]], facts: [], done: ["#ok"] };
  const bare = jsdomPage("https://careers.employer.example/apply", "<!doctype html><html><head><meta name=\"acme-portal\"></head><body></body></html>");
  assert.equal(createTableAdapter(marked, bare.context), undefined);
  assert.equal(detectReader([{ name: "acme", css: marked.marks }], bare.document), null);
  bare.close();
  const page = jsdomPage("https://careers.employer.example/apply", "<!doctype html><html><head><meta name=\"acme-portal\"></head><body><form id=\"acme-form\"></form></body></html>");
  assert.equal(createTableAdapter(marked, page.context)?.host, "acme");
  assert.equal(detectReader([{ name: "acme", css: marked.marks }], page.document), "acme");
  page.close();
});
