import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { jsdomPage } from "./jsdom-page";
import { createTableAdapter, formatDate, matchOption, pageOrder, rowValue } from "../adapters/table.js";
import { tableProblems } from "../adapters/table-format.js";
import { selectorProblem } from "../adapters/select.js";
import { JSDOM } from "jsdom";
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

// Every string a table holds that is a selector, by the key it sits under.
function tableSelectors(value: unknown, key = ""): string[] {
  if (typeof value === "string") return ["system", "label", "fact", "date", "text", "pages", "skip"].includes(key) ? [] : [value];
  if (Array.isArray(value)) return value.flatMap(v => tableSelectors(v, key));
  if (value && typeof value === "object") return Object.entries(value).flatMap(([k, v]) => tableSelectors(v, k === "fields" ? "" : k));
  return [];
}

test("every selector in every bundled table is one the reader can read", () => {
  const doc = new JSDOM("").window.document;
  for (const file of tableFiles) {
    const problems = tableSelectors(JSON.parse(readFileSync(path.join(root, "adapters/tables", file), "utf8"))).map(s => selectorProblem(s, doc)).filter(Boolean);
    assert.deepEqual(problems, [], file);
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

// Dayforce on 2026-12-05 reads an uploaded resume and opens an editor per
// role it found, each already filled and unsaved.
test("an open editor that already names a row is that row's; one holding another row is left alone", async () => {
  const entries = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [],
    entries: [{ fact: "experience", list: "#jobs > li", add: "#add", save: "button.save", fields: { company: "input.company", title: "input.title" } }],
  };
  const editor = (title: string, company: string) => `<li><input class="title" value="${title}"><input class="company" value="${company}"><button class="save">Update</button></li>`;
  const page = jsdomPage("https://demo.example/apply", `<!doctype html><html><body><button id="add">Add</button><ul id="jobs">${editor("Intern", "Initech")}${editor("", "Globex")}</ul></body></html>`);
  const list = page.document.getElementById("jobs")!;
  const save = (li: Element) => li.querySelector("button")!.addEventListener("click", () => {
    li.textContent = `${(li.querySelector(".title") as HTMLInputElement).value} at ${(li.querySelector(".company") as HTMLInputElement).value}`;
  });
  for (const li of list.children) save(li);
  page.document.getElementById("add")!.addEventListener("click", () => {
    const li = page.document.createElement("li");
    li.innerHTML = '<input class="title"><input class="company"><button class="save">Update</button>';
    save(li);
    list.append(li);
  });
  page.context.profile = { experience: [{ company: "Acme", title: "Engineer" }, { company: "Globex", title: "Analyst" }] };
  const adapter = createTableAdapter(entries, page.context)!;
  const [field] = await adapter.read();
  page.operation.start();
  await adapter.fill(field!, "2 entries", null);
  page.operation.finish();
  // Initech is not a row: its editor stays open for the person.
  assert.deepEqual([...list.children].map(li => (li.querySelector("input") ? "editor" : li.textContent)), ["editor", "Analyst at Globex", "Engineer at Acme"]);
  page.close();
});

test("a control the page draws again after it was read is found again", async () => {
  const demo = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [{ fact: "city", control: "#city" }] };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><div id="box"><input id="city"></div></body></html>');
  const adapter = createTableAdapter(demo, page.context)!;
  const [city] = await adapter.read();
  // Dayforce redraws its state list when the country is picked.
  page.document.getElementById("box")!.innerHTML = '<input id="city">';
  page.operation.start();
  assert.equal(await adapter.fill(city!, "Jersey City", null), true);
  page.operation.finish();
  assert.equal((page.document.getElementById("city") as HTMLInputElement).value, "Jersey City");
  assert.equal(adapter.current(city!), "Jersey City");
  page.close();
});

test("an editor the page opened and would not save does not stop the other rows", async () => {
  const entries = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [],
    entries: [{ fact: "experience", list: "#jobs > li", add: "#add", save: "button.save", fields: { company: "input.company", title: "input.title" } }],
  };
  // Each editor saves only with a reason the profile does not hold.
  const editor = (company: string) => `<li><input class="title"><input class="company" value="${company}"><input class="reason"><button class="save">Update</button></li>`;
  const page = jsdomPage("https://demo.example/apply", `<!doctype html><html><body><button id="add">Add</button><ul id="jobs">${editor("Acme")}${editor("Globex")}</ul></body></html>`);
  for (const li of page.document.querySelectorAll("#jobs > li")) {
    li.querySelector("button")!.addEventListener("click", () => {
      if ((li.querySelector(".reason") as HTMLInputElement).value) li.textContent = "saved";
    });
  }
  page.context.profile = { experience: [{ company: "Acme", title: "Engineer" }, { company: "Globex", title: "Analyst" }] };
  const adapter = createTableAdapter(entries, page.context)!;
  const [field] = await adapter.read();
  page.operation.start();
  await adapter.fill(field!, "2 entries", null);
  page.operation.finish();
  assert.deepEqual([...page.document.querySelectorAll(".title")].map(i => (i as HTMLInputElement).value), ["Engineer", "Analyst"]);
  // Open editors that name their company are the person's entries, waiting on a reason.
  assert.equal(adapter.current(field!), "2 entries");
  page.close();
});

test("a search picker takes an option every word of a longer name is in", async () => {
  const page = jsdomPage(ONECLICK, '<!doctype html><html><body><div data-test="personal-info-location"><spl-autocomplete></spl-autocomplete></div></body></html>');
  const input = autocomplete(page.document, page.document.querySelector("spl-autocomplete")!, () => ["+1 United States Minor Outlying Islands", "+1 United States of America"]);
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const location = (await adapter.read()).find(f => f.fact === "location")!;
  page.operation.start();
  assert.equal(await adapter.fill(location, "United States", null), true);
  page.operation.finish();
  assert.equal(input.value, "+1 United States of America");
  page.close();
});

test("an editor is a row's only by its own company box, and a second role there by its title", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [],
    entries: [{ fact: "experience", list: "#jobs > li", add: "#add", fields: { company: "input.company", title: "input.title", description: "textarea" } }],
  };
  const editor = (company: string, title: string, about: string) => `<li><input class="company" value="${company}"><input class="title" value="${title}"><textarea>${about}</textarea></li>`;
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><ul id="jobs">' +
    editor("Acme", "Engineer", "Moved services to Google Cloud") + editor("Vitro", "Intern", "") + editor("Vitro", "Developer", "") +
    '</ul><button id="add">Add</button></body></html>');
  const doc = page.document;
  doc.getElementById("add")!.addEventListener("click", () => { doc.getElementById("jobs")!.insertAdjacentHTML("beforeend", editor("", "", "")); });
  page.context.profile = { experience: [{ company: "Google", title: "SRE", description: "Kept it up" }, { company: "Vitro", title: "Developer", description: "Built it" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const [field] = await adapter.read();
  page.operation.start();
  await adapter.fill(field!, "2 entries", null);
  page.operation.finish();
  const rows = [...doc.querySelectorAll("#jobs > li")].map(li => [(li.querySelector(".company") as HTMLInputElement).value, (li.querySelector("textarea") as HTMLTextAreaElement).value]);
  // Google is not Acme's editor for naming Google in its text: it gets one of its own.
  assert.deepEqual(rows, [["Acme", "Moved services to Google Cloud"], ["Vitro", ""], ["Vitro", "Built it"], ["Google", "Kept it up"]]);
  page.close();
});

test("a search picker does not take a place that only holds the value's words after others", async () => {
  const page = jsdomPage(ONECLICK, '<!doctype html><html><body><div data-test="personal-info-location"><spl-autocomplete></spl-autocomplete></div></body></html>');
  const input = autocomplete(page.document, page.document.querySelector("spl-autocomplete")!, () => ["South Portland, Maine, US"]);
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const location = (await adapter.read()).find(f => f.fact === "location")!;
  page.operation.start();
  assert.equal(await adapter.fill(location, "Portland, Maine", null), false);
  page.operation.finish();
  assert.equal(input.value, "");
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

const ONECLICK = "https://jobs.smartrecruiters.com/oneclick-ui/company/Intelerad/publication/7131bdd4-3002-4bf5-a587-2ef4d4b1b409?dcr_ci=Intelerad";

// The personal-information section of SmartRecruiters' oneclick-ui form as
// served on 2026-11-29: spl-input web components whose <input> sits in their
// open shadow root, beside a nested spl-internal-form-field shadow root.
test("SmartRecruiters' table reads and fills the inputs inside spl-input's shadow root", async () => {
  const page = jsdomPage(ONECLICK, `<!doctype html><html><body>${fixture("smartrecruiters-oneclick-personal.html")}</body></html>`);
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  assert.equal(adapter.ready(), true);
  const fields = await adapter.read();
  const keys = fields.map(f => f.key);
  // The email and its confirmation both take the email, keyed apart.
  assert.deepEqual(keys.slice(0, 4), ["fact:first_name", "fact:last_name", "fact:email", "fact:email:2"]);
  assert.equal(fields[3]!.fact, "email");
  const first = fields[0]!;
  page.operation.start();
  await adapter.fill(first, "Alex", null);
  page.operation.finish();
  assert.equal(adapter.current(first), "Alex");
  assert.equal(page.document.querySelector("spl-input#first-name-input")!.shadowRoot!.querySelector("input")!.value, "Alex");
  page.close();
});

// An spl-autocomplete as jobs.smartrecruiters.com/oneclick-ui/company/BoschGroup
// served it on 2026-12-05: its input two shadow roots down, and the
// spl-select-option list it offers for what was typed in its own shadow root.
function autocomplete(document: Document, host: Element, offer: (typed: string) => string[]) {
  const shadow = host.attachShadow({ mode: "open" });
  shadow.innerHTML = "<div><spl-input></spl-input><div class=\"list\"></div></div>";
  const inner = shadow.querySelector("spl-input")!.attachShadow({ mode: "open" });
  inner.innerHTML = "<div><input type=\"text\" role=\"combobox\"></div>";
  const input = inner.querySelector("input")!;
  const list = shadow.querySelector(".list")!;
  input.addEventListener("input", () => {
    list.innerHTML = "";
    for (const text of offer(input.value)) {
      const option = document.createElement("spl-select-option");
      option.textContent = text;
      option.addEventListener("click", () => {
        input.value = text;
        list.innerHTML = "";
      });
      list.append(option);
    }
  });
  return input;
}

test("a search picker types the value and clicks the option it offers", async () => {
  const page = jsdomPage(ONECLICK, '<!doctype html><html><body><div data-test="personal-info-location"><spl-autocomplete></spl-autocomplete></div></body></html>');
  const cities = ["New York, NY, US", "Newark, NJ, US"];
  const input = autocomplete(page.document, page.document.querySelector("spl-autocomplete")!, typed => [...cities.filter(c => c.startsWith(typed)), "Cannot find your city? Click here to fill in manually"]);
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const fields = await adapter.read();
  const location = fields.find(f => f.fact === "location")!;
  assert.equal(location.kind, "select");
  page.operation.start();
  assert.equal(await adapter.fill(location, "New York, NY", null), true);
  assert.equal(input.value, "New York, NY, US");
  assert.equal(adapter.current(location), "New York, NY, US");
  // Nothing offered matches: what was offered goes back to the panel, and
  // the last spelling typed is not left in the box as an answer.
  assert.equal(await adapter.fill(location, "Atlantis", null), false);
  assert.ok((location as FormField & { _seen?: string[] })._seen!.some(s => s.startsWith("Cannot find your city")));
  assert.equal(input.value, "");
  page.operation.finish();
  page.close();
});

test("a search picker takes no other place that only shares a word with the typed text", async () => {
  const page = jsdomPage(ONECLICK, '<!doctype html><html><body><div data-test="personal-info-location"><spl-autocomplete></spl-autocomplete></div></body></html>');
  // The page offers the state's cities for a bare state.
  const input = autocomplete(page.document, page.document.querySelector("spl-autocomplete")!, typed => (typed === "NY" ? ["Albany, NY, US", "Troy, NY, US"] : []));
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const location = (await adapter.read()).find(f => f.fact === "location")!;
  page.operation.start();
  assert.equal(await adapter.fill(location, "Ithaca, NY, United States | Ithaca | NY", null), false);
  page.operation.finish();
  assert.equal(input.value, "");
  page.close();
});

// The screening page of the same form on 2026-12-05: its questions inside
// sr-screening-questions-form's shadow root, a yes or no drawn as spl-radio
// elements named by their label attribute, and no profile fact on the page.
test("SmartRecruiters' screening page is a form of questions alone", async () => {
  const page = jsdomPage(ONECLICK.replace("?", "/screening?"), "<!doctype html><html><body><sr-screening-questions-form></sr-screening-questions-form></body></html>");
  const shadow = page.document.querySelector("sr-screening-questions-form")!.attachShadow({ mode: "open" });
  shadow.innerHTML = "<div>" +
    '<div data-test="question-container"><spl-radio-group required=""><span slot="label-content">Have you worked here before?</span><spl-radio role="radio" label="Yes" aria-checked="false"></spl-radio><spl-radio role="radio" label="No" aria-checked="false"></spl-radio></spl-radio-group></div>' +
    '<div data-test="question-container"><spl-autocomplete required=""><span slot="label-content">Notice period</span></spl-autocomplete></div>' +
    "</div>";
  for (const radio of shadow.querySelectorAll("spl-radio")) {
    radio.addEventListener("click", () => {
      for (const r of shadow.querySelectorAll("spl-radio")) r.setAttribute("aria-checked", String(r === radio));
    });
  }
  const notice = autocomplete(page.document, shadow.querySelector("spl-autocomplete")!, () => ["Immediate joiner", "Less than 30 days"]);
  // A list left drawn by another control in the same form is not this
  // question's.
  const other = page.document.createElement("spl-autocomplete");
  shadow.firstElementChild!.prepend(other);
  other.attachShadow({ mode: "open" }).innerHTML = "<div><spl-select-option>Immediate joiner</spl-select-option></div>";
  // Its list opens on a click, as the live one does.
  notice.addEventListener("click", () => notice.dispatchEvent(new page.window.Event("input")));
  let strayClicks = 0;
  other.shadowRoot!.querySelector("spl-select-option")!.addEventListener("click", () => strayClicks++);
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  assert.equal(adapter.ready(), true);
  const fields = await adapter.read();
  assert.deepEqual(fields.map(f => [f.label, f.kind, f.required]), [["Have you worked here before?", "select", true], ["Notice period", "select", true]]);
  assert.deepEqual(fields[0]!.options, ["Yes", "No"]);
  page.operation.start();
  assert.equal(await adapter.fill(fields[0]!, "No", null), true);
  assert.equal(await adapter.fill(fields[1]!, "Immediate joiner", null), true);
  page.operation.finish();
  assert.equal(adapter.current(fields[0]!), "No");
  assert.equal(notice.value, "Immediate joiner");
  assert.equal(strayClicks, 0);
  page.close();
});

// The consent section as oneclick-ui's public bundle drew it on
// 2026-12-05: one spl-checkbox per consent, each marking itself required,
// its label slotted in, its input in its shadow root.
test("each SmartRecruiters consent is its own yes or no, required as it says", async () => {
  const page = jsdomPage(ONECLICK.replace("?", "/screening?"), "<!doctype html><html><body><oc-consent-decisions><div>" +
    '<spl-checkbox data-test="consent-box" required=""><span slot="label-content">I agree to the privacy policy</span></spl-checkbox>' +
    '<spl-checkbox data-test="consent-box"><span slot="label-content">Keep me in the talent pool</span></spl-checkbox>' +
    "</div></oc-consent-decisions></body></html>");
  for (const box of page.document.querySelectorAll("spl-checkbox")) box.attachShadow({ mode: "open" }).innerHTML = '<div><input type="checkbox"></div>';
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const fields = await adapter.read();
  assert.deepEqual(fields.map(f => [f.label, f.kind, f.required]), [["I agree to the privacy policy", "yesno", true], ["Keep me in the talent pool", "yesno", false]]);
  page.operation.start();
  for (const f of fields) assert.equal(await adapter.fill(f, "Yes", null), true);
  page.operation.finish();
  assert.deepEqual(fields.map(f => adapter.current(f)), ["Yes", "Yes"]);
  page.close();
});

test("a choice drawn as role=radio takes the first alternative it offers, not every one", async () => {
  const page = jsdomPage(ONECLICK.replace("?", "/screening?"), "<!doctype html><html><body><sr-screening-questions-form></sr-screening-questions-form></body></html>");
  const shadow = page.document.querySelector("sr-screening-questions-form")!.attachShadow({ mode: "open" });
  shadow.innerHTML = '<div><div data-test="question-container"><spl-radio-group><span slot="label-content">Consent</span><spl-radio role="radio" label="Yes" aria-checked="false"></spl-radio><spl-radio role="radio" label="I agree" aria-checked="false"></spl-radio></spl-radio-group></div></div>';
  for (const radio of shadow.querySelectorAll("spl-radio")) {
    radio.addEventListener("click", () => {
      for (const r of shadow.querySelectorAll("spl-radio")) r.setAttribute("aria-checked", String(r === radio));
    });
  }
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const [consent] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(consent!, "Yes | I agree", null), true);
  page.operation.finish();
  assert.equal(adapter.current(consent!), "Yes");
  page.close();
});

// The drop zone on 2026-12-05 lists the file it took and empties its input.
test("a resume the drop zone already lists is read as there, so it is kept", async () => {
  const page = jsdomPage(ONECLICK, '<!doctype html><html><body><spl-dropzone data-test="resume-upload"></spl-dropzone></body></html>');
  page.document.querySelector("spl-dropzone")!.attachShadow({ mode: "open" }).innerHTML = '<div><input type="file"><ul><li><span class="c-spl-file-list-item-name">tailored.pdf</span></li></ul></div>';
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const resume = (await adapter.read()).find(f => f.fact === "resume")!;
  assert.equal(adapter.current(resume), "tailored.pdf");
  page.close();
});

test("fields read in page order across shadow roots", () => {
  const page = jsdomPage("https://demo.example/", "<!doctype html><html><body><x-a></x-a><x-b></x-b></body></html>");
  const a = page.document.querySelector("x-a")!.attachShadow({ mode: "open" });
  a.innerHTML = "<div><input id=\"one\"><input id=\"two\"></div>";
  const b = page.document.querySelector("x-b")!.attachShadow({ mode: "open" });
  b.innerHTML = "<div><input id=\"three\"></div>";
  const [one, two, three] = [a.getElementById("one")!, a.getElementById("two")!, b.getElementById("three")!];
  assert.equal(pageOrder(one, two), -1);
  assert.equal(pageOrder(three, one), 1);
  assert.equal(pageOrder(two, three), -1);
  page.close();
});

test("SmartRecruiters' posting offers its apply link and is not the form", () => {
  const page = jsdomPage("https://jobs.smartrecruiters.com/BoschGroup/744000165387458", '<!doctype html><html><body><a id="st-apply" href="https://jobs.smartrecruiters.com/oneclick-ui/company/BoschGroup/publication/c2f7e8a2">I\'m interested</a></body></html>');
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  assert.equal(adapter.ready(), false);
  assert.equal(adapter.applyButton!()?.id, "st-apply");
  assert.equal(adapter.submitted(), false);
  page.close();
});

test("the format takes pickers on facts and entry fields, and a table without done", () => {
  const base = { system: "x", label: "X", pages: ["https://x.example/*"], facts: [] };
  assert.deepEqual(tableProblems(base), []);
  assert.deepEqual(tableProblems({ ...base, facts: [{ fact: "location", control: "input", picker: { option: "li", search: true } }] }), []);
  assert.ok(tableProblems({ ...base, facts: [{ fact: "location", control: "input", picker: { option: "li", typed: true } }] }).some(p => p.includes("unknown key typed")));
  assert.ok(tableProblems({ ...base, facts: [{ fact: "location", control: "input", picker: { label: "span" } }] }).length);
  assert.deepEqual(tableProblems({ ...base, entries: [{ fact: "experience", list: "li", add: "b", fields: { company: { control: "input", picker: { option: "li", search: true } } } }] }), []);
});

// The phone's country list on jobs.smartrecruiters.com/oneclick-ui on
// 2026-12-05: a button showing only a flag, and the picked option marked
// inside the option's own shadow root. A click on the option already picked
// leaves the list open, so the reader does not open it for that value.
test("a picker that shows no text reads its choice from the option marked picked, once a fill has picked it", async () => {
  const page = jsdomPage(ONECLICK, "<!doctype html><html><body><spl-phone-field></spl-phone-field></body></html>");
  const shadow = page.document.querySelector("spl-phone-field")!.attachShadow({ mode: "open" });
  shadow.innerHTML = '<div><spl-select><button role="combobox"></button></spl-select><spl-select-option value="CA">Canada +1</spl-select-option><spl-select-option value="US">United States +1</spl-select-option></div>';
  shadow.querySelector("spl-select")!.attachShadow({ mode: "open" }).innerHTML = '<div><button role="combobox" aria-label="Country code"></button></div>';
  for (const option of shadow.querySelectorAll("spl-select-option")) {
    option.attachShadow({ mode: "open" }).innerHTML = `<spl-dropdown-item></spl-dropdown-item>`;
    option.shadowRoot!.querySelector("spl-dropdown-item")!.attachShadow({ mode: "open" }).innerHTML = `<div role="option" aria-selected="${option.getAttribute("value") === "US"}"></div>`;
  }
  let opened = 0;
  shadow.querySelector("spl-select")!.shadowRoot!.querySelector("button")!.addEventListener("click", () => opened++);
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const country = (await adapter.read()).find(f => f.fact === "phone_country")!;
  // Preset by the page (from where the visitor is), not the person's answer.
  assert.equal(adapter.current(country), "");
  page.operation.start();
  assert.equal(await adapter.fill(country, "United States", null), true);
  page.operation.finish();
  assert.equal(opened, 0);
  assert.equal(adapter.current(country), "United States +1");
  page.close();
});

test("a fact answered by one of several radios reads them as its options and checks the one its value names", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"],
    facts: [{ fact: "first_name", control: "#first" }, { fact: "work_authorized", choices: "input[type=\"radio\"][name=\"eligible\"]" }],
    questions: [{ box: "fieldset", label: "legend", choices: "input[type=\"radio\"]" }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input id="first">' +
    '<fieldset><legend>Are you eligible to work here?</legend>' +
    '<input type="radio" name="eligible" id="e1" value="true"><label for="e1">Yes</label>' +
    '<input type="radio" name="eligible" id="e2" value="false"><label for="e2">No</label></fieldset></body></html>');
  const adapter = createTableAdapter(demo, page.context)!;
  const fields = await adapter.read();
  // The radios are the fact's, not a question as well.
  assert.deepEqual(fields.map(f => f.key), ["fact:first_name", "fact:work_authorized"]);
  const eligible = fields[1]!;
  assert.equal(eligible.kind, "select");
  assert.deepEqual(eligible.options, ["Yes", "No"]);
  page.operation.start();
  assert.equal(await adapter.fill(eligible, "No", null), true);
  assert.equal((page.document.getElementById("e2") as HTMLInputElement).checked, true);
  assert.equal(adapter.current(eligible), "No");
  page.operation.finish();
  page.close();
});

test("an entry value may take several controls, each its own part of a date", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [],
    entries: [{
      fact: "education", list: "#schools > li", add: "#add",
      fields: { school: "input.school", end: [{ control: "select.month", date: "MMMM" }, { control: "input.year", date: "YYYY" }] },
    }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><ul id="schools"><li><input class="school">' +
    '<select class="month"><option value="">Month</option><option value="5">May</option><option value="6">June</option></select>' +
    '<input class="year"></li></ul><button id="add">Add</button></body></html>');
  page.context.profile = { education: [{ school: "State University", end: "2022-06" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const fields = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(fields.find(f => f.fact === "education")!, "", null), true);
  page.operation.finish();
  assert.equal((page.document.querySelector("select.month") as HTMLSelectElement).value, "6");
  assert.equal((page.document.querySelector("input.year") as HTMLInputElement).value, "2022");
  assert.deepEqual(tableProblems({ ...demo, entries: [{ ...demo.entries[0]!, fields: { end: [] } }] }).length, 1);
  page.close();
});

test("a control a form names only by its words is found by them", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"],
    facts: [{ fact: "city", control: "div.row:has(> label:has-text(\"city\")) input" }],
    entries: [{ fact: "experience", list: "#jobs > li", add: "button:has-text(\"Add experience\")", fields: { company: "input" } }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body>' +
    '<div class="row"><label>State</label><input id="state"></div><div class="row"><label>Current  City</label><input id="city"></div>' +
    '<ul id="jobs"></ul><button>Add education</button><button id="addjob">Add Experience</button></body></html>');
  page.document.getElementById("addjob")!.addEventListener("click", () => page.document.getElementById("jobs")!.insertAdjacentHTML("beforeend", "<li><input></li>"));
  page.context.profile = { experience: [{ company: "Acme" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const fields = await adapter.read();
  assert.equal((fields.find(f => f.fact === "city") as any)._el.id, "city");
  page.operation.start();
  assert.equal(await adapter.fill(fields.find(f => f.fact === "experience")!, "", null), true);
  page.operation.finish();
  assert.equal((page.document.querySelector("#jobs input") as HTMLInputElement).value, "Acme");
  page.close();
});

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

test("Dayforce's personal rows no fact names are read as questions, and a fact's row is not", async () => {
  const row = (id: string, label: string, control: string) =>
    `<div class="ant-row ant-form-item-row" test-id="personal-info-${id}-form-item"><div class="ant-form-item-label"><label class="ant-form-item-required">${label}</label></div><div>${control}</div></div>`;
  const page = jsdomPage("https://jobs.dayforcehcm.com/en-US/barrett/CANDIDATEPORTAL/jobs/8060/apply/manualApplication", '<!doctype html><html><body><form id="personalInfo">' +
    row("email", "Email Address", '<input id="jobPostingApplication_personalInfo_email" class="ant-input">') +
    row("preferredcontactmethod", "Preferred Contact Method", '<div class="ant-select"><input role="combobox" id="jobPostingApplication_personalInfo_preferredContactMethod"></div>') +
    row("home-phone", "Home Phone Number", '<div class="ant-select"><input role="combobox"></div><input class="ant-input" id="jobPostingApplication_personalInfo_homePhone">') +
    row("candidatesourcedescription", "Additional Details", '<input class="ant-input" id="jobPostingApplication_personalInfo_candidateSourceDescription">') +
    "</form></body></html>");
  const adapter = createTableAdapter(table("dayforcehcm"), page.context)!;
  const fields = await adapter.read();
  assert.deepEqual(fields.map(f => f.fact ?? `${f.label}: ${f.kind}`), ["email", "Preferred Contact Method: select", "Additional Details: text"]);
  assert.ok(fields.slice(1).every(f => f.required));
  page.close();
});

// A table the API published for this system replaces the bundled one for
// the reads that follow; another system's, or one the format check refuses,
// leaves the bundled one in use.
test("a published table for the same system takes over from the bundled one", async () => {
  const bundled = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [{ fact: "email", control: "#old" }] };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input id="old"><input id="new"></body></html>');
  const adapter = createTableAdapter(bundled, page.context)!;
  const controlOf = async () => ((await adapter.read())[0] as any)._el.id;
  assert.equal(await controlOf(), "old");
  assert.equal(adapter.useTable!({ ...bundled, system: "other" }), false);
  assert.equal(adapter.useTable!({ ...bundled, facts: "no" }), false);
  assert.equal(adapter.useTable!(null), false);
  assert.equal(await controlOf(), "old");
  assert.equal(adapter.useTable!({ ...bundled, facts: [{ fact: "email", control: "#new" }] }), true);
  assert.equal(await controlOf(), "new");
  page.close();
});

test("a dialing code list takes a one-word country after its code", async () => {
  const page = jsdomPage(ONECLICK, '<!doctype html><html><body><div data-test="personal-info-location"><spl-autocomplete></spl-autocomplete></div></body></html>');
  const input = autocomplete(page.document, page.document.querySelector("spl-autocomplete")!, () => ["+1 Indiana", "+91 India"]);
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  const location = (await adapter.read()).find(f => f.fact === "location")!;
  page.operation.start();
  assert.equal(await adapter.fill(location, "India", null), true);
  assert.equal(input.value, "+91 India");
  page.operation.finish();
  page.close();
});

test("a resume's reading of a name is the row's editor, and an editor with only a preset date is a blank one", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [],
    entries: [{ fact: "experience", list: "#jobs > li", add: "#add", fields: { company: "input.company", title: "input.title", start: "input.start" } }],
  };
  const editor = (company: string, title: string, start: string) => `<li><input class="company" value="${company}"><input class="title" value="${title}"><input class="start" value="${start}"></li>`;
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><ul id="jobs">' + editor("Google LLC", "", "") + editor("", "", "2026-01") + '</ul><button id="add">Add</button></body></html>');
  const doc = page.document;
  let added = 0;
  doc.getElementById("add")!.addEventListener("click", () => { added++; doc.getElementById("jobs")!.insertAdjacentHTML("beforeend", editor("", "", "")); });
  page.context.profile = { experience: [{ company: "Google", title: "SRE" }, { company: "Acme", title: "Engineer" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const [field] = await adapter.read();
  page.operation.start();
  await adapter.fill(field!, "2 entries", null);
  page.operation.finish();
  const rows = [...doc.querySelectorAll("#jobs > li")].map(li => [(li.querySelector(".company") as HTMLInputElement).value, (li.querySelector(".title") as HTMLInputElement).value]);
  assert.deepEqual(rows, [["Google LLC", "SRE"], ["Acme", "Engineer"]]);
  assert.equal(added, 0);
  page.close();
});

test("an upload waits out what the table says the page shows while it reads the file", async () => {
  const demo = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [{ fact: "resume", control: "#file", busy: "#reading" }] };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input type="file" id="file"></body></html>');
  const doc = page.document;
  // The page shows nothing new while its server reads the file, then drops its dialog.
  doc.getElementById("file")!.addEventListener("change", () => {
    doc.body.insertAdjacentHTML("beforeend", '<div id="reading">Analyzing applicant information...</div>');
    setTimeout(() => doc.getElementById("reading")!.remove(), 2500);
  });
  // jsdom has no DataTransfer, and a file input takes only a FileList.
  const g = globalThis as unknown as { DataTransfer?: unknown };
  const had = g.DataTransfer;
  g.DataTransfer = class { list: File[] = []; items = { add: (f: File) => this.list.push(f) }; get files() { return this.list; } };
  Object.defineProperty(doc.getElementById("file")!, "files", { writable: true, value: [] });
  const adapter = createTableAdapter(demo, page.context)!;
  const [resume] = await adapter.read();
  page.operation.start();
  const started = Date.now();
  assert.equal(await adapter.fill(resume!, null, new page.window.File(["x"], "resume.pdf")), true);
  page.operation.finish();
  assert.ok(Date.now() - started >= 2500, "the fill went on while the page was still reading");
  assert.equal(doc.getElementById("reading"), null);
  g.DataTransfer = had;
  page.close();
});

test("a list's no-answer option is never what a fill takes for No", async () => {
  const page = jsdomPage(AMSIVE, '<!doctype html><html><body><form id="f"><div class="q"><label>Authorized?</label><select><option value="0">No answer</option><option value="1">Yes, I am authorized</option><option value="2">No, I am not authorized</option></select></div></form></body></html>');
  const demo = { system: "demo", label: "Demo", pages: ["https://*/*"], form: "#f", facts: [], blank: 'option[value="0"]:first-child', questions: [{ box: ".q", label: "label", control: "select" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const [field] = await adapter.read();
  assert.deepEqual(field!.options, ["Yes, I am authorized", "No, I am not authorized"]);
  page.operation.start();
  assert.equal(await adapter.fill(field!, "No", null), true);
  page.operation.finish();
  assert.equal(adapter.current(field!), "No, I am not authorized");
  page.close();
});

test("a list with no blank options reads its first option as the answer it holds", async () => {
  const page = jsdomPage(AMSIVE, '<!doctype html><html><body><form id="f"><div class="q"><label>Shift</label><select><option value="day">Day</option><option value="night">Night</option></select></div></form></body></html>');
  const demo = { system: "demo", label: "Demo", pages: ["https://*/*"], form: "#f", facts: [], questions: [{ box: ".q", label: "label", control: "select" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const [field] = await adapter.read();
  assert.equal(adapter.current(field!), "Day");
  page.close();
});

const BAMBOO = "https://geospectrum.bamboohr.com/careers/319";

// BambooHR's lists are menus drawn outside the form when their button is
// opened: from the keyboard only, as a script's click does not open them.
function bambooMenus(document: Document, options: Record<string, string[]>) {
  for (const button of document.querySelectorAll<HTMLButtonElement>("button.fab-SelectToggle")) {
    const name = button.closest(".fab-Select")!.querySelector("select")!.name;
    button.addEventListener("keydown", (e) => {
      if ((e as KeyboardEvent).key !== "Enter" || button.getAttribute("aria-expanded") === "true") return;
      button.setAttribute("aria-expanded", "true");
      const menu = document.createElement("div");
      menu.className = "fab-MenuList";
      menu.setAttribute("role", "listbox");
      for (const text of options[name] || []) {
        const option = document.createElement("div");
        option.setAttribute("role", "option");
        option.innerHTML = `<div><div><div>${text}</div></div></div>`;
        option.addEventListener("click", () => {
          button.querySelector(".fab-SelectToggle__guts")!.innerHTML = `<div class="fab-SelectToggle__content">${text}</div><div class="fab-SelectToggle__toggleButton"></div>`;
          button.setAttribute("aria-expanded", "false");
          menu.remove();
        });
        menu.append(option);
      }
      document.body.append(menu);
    });
  }
}

test("BambooHR's form is read as its facts, its custom questions and its own lists", async () => {
  const page = jsdomPage(BAMBOO, fixture("bamboohr-application.html"));
  const adapter = createTableAdapter(table("bamboohr"), page.context)!;
  const fields = await adapter.read();
  const facts = fields.filter(f => f.fact).map(f => f.fact);
  for (const fact of ["first_name", "last_name", "email", "phone", "address", "city", "state", "postal_code", "country", "resume", "desired_salary", "website", "linkedin", "school", "gender", "ethnicity", "veteran"]) assert.ok(facts.includes(fact), fact);
  const questions = fields.filter(f => !f.fact).map(f => `${f.label}: ${f.kind}${f.required ? " *" : ""}`);
  assert.deepEqual(questions, [
    "Date Available: text *",
    "Highest Education Obtained: select *",
    "Who referred you for this position?: text",
    "Have you lived in Canada for at least five (5) years consecutively?: select *",
    "How many years of experience do you have related to this specific role?: text *",
    "Under what employability status are you legally entitled to work?: select *",
    "There's no need to include a Cover Letter, but feel free to share below any information about yourself that may be helpful for us to know!: long",
  ]);
  // A list still on its placeholder is unanswered, and so is one still on the page's preset.
  assert.equal(adapter.current(fields.find(f => f.fact === "state")!), "");
  assert.equal(adapter.current(fields.find(f => f.fact === "country")!), "");
  assert.deepEqual(byLabel(fields, "Under what employability").options, ["Canadian Citizen", "Permanent Resident", "Foreign Work Permit", "Student Work Permit"]);
  page.close();
});

test("a BambooHR list that opens only from the keyboard takes its pick", async () => {
  const page = jsdomPage(BAMBOO, fixture("bamboohr-application.html"));
  bambooMenus(page.document, { "state.value": ["New Brunswick", "New York", "Nova Scotia"], "countryId.value": ["Canada", "United States"], genderId: ["Female", "Male", "Decline to Answer"] });
  const adapter = createTableAdapter(table("bamboohr"), page.context)!;
  const fields = await adapter.read();
  const state = fields.find(f => f.fact === "state")!;
  page.operation.start();
  assert.equal(await adapter.fill(state, "NY | New York", null), true);
  const country = fields.find(f => f.fact === "country")!;
  assert.equal(await adapter.fill(country, "United States", null), true);
  assert.equal(adapter.current(country), "United States");
  assert.equal(await adapter.fill(fields.find(f => f.fact === "veteran")!, "Not a Veteran", null), true);
  page.operation.finish();
  assert.equal(adapter.current(state), "New York");
  assert.equal((page.document.getElementById("notVeteran") as HTMLInputElement).checked, true);
  page.close();
});

test("BambooHR's resume reads as the file it lists once its input is gone", async () => {
  const page = jsdomPage(BAMBOO, fixture("bamboohr-application.html"));
  const adapter = createTableAdapter(table("bamboohr"), page.context)!;
  const resume = (await adapter.read()).find(f => f.fact === "resume")!;
  const upload = page.document.querySelector('input[name="resumeFileId"]')!.closest('[data-fabric-component="FileUpload"]')!;
  upload.querySelector('[data-fabric-component="FileUploadInput"]')!.outerHTML = '<div data-fabric-component="FileUploadList"><div><span>resume.pdf</span><button type="button" aria-label="remove file"></button></div></div>';
  assert.equal(adapter.current(resume), "resume.pdf");
  // Read again, the resume is still there, from where the page lists it.
  const again = (await adapter.read()).find(f => f.fact === "resume")!;
  assert.equal(adapter.current(again), "resume.pdf");
  page.close();
});

test("a list that opens on a click is never sent Enter unless its table says so", async () => {
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="f"><button id="b" aria-haspopup="listbox" type="button">Pick</button></form></body></html>');
  const doc = page.document;
  let enters = 0;
  const button = doc.getElementById("b")!;
  button.addEventListener("keydown", (e) => { if ((e as KeyboardEvent).key === "Enter") enters++; });
  // Its options come late, after the reader's short wait.
  button.addEventListener("click", () => setTimeout(() => doc.body.insertAdjacentHTML("beforeend", '<div role="listbox"><div role="option">Yes</div></div>'), 600));
  const demo = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], form: "#f", facts: [{ fact: "willing_to_relocate", control: "#b", picker: { option: '[role="option"]' } }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const [field] = await adapter.read();
  page.operation.start();
  await adapter.fill(field!, "Yes", null);
  page.operation.finish();
  assert.equal(enters, 0);
  page.close();
});
