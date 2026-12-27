import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter, formatDate, matchOption, pageOrder, rowValue } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { detectReader } from "../runtime/detect";
import { tableProblems } from "../adapters/table-format.js";
import { root, table, byLabel } from "./table-helpers";

// How the form-table reader (adapters/table.js) behaves, on small pages built
// for each case. Cases for one system's table live in its own file.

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
  // Two roles at one employer are two entries.
  page.context.profile = { experience: [{ company: "Acme", title: "Engineer" }, { company: "Globex", title: "Analyst" }, { company: "Acme", title: "Intern" }] };
  const adapter = createTableAdapter(entries, page.context)!;
  const [field] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(field!, "3 entries", null), true);
  const filled = ["Intern at Acme", "Analyst at Globex", "Engineer at Acme"];
  assert.deepEqual([...list.children].map(li => li.textContent), filled);
  assert.equal(adapter.current(field!), "3 entries");
  // Filled again, every row is already listed.
  assert.equal(await adapter.fill(field!, "3 entries", null), false);
  assert.deepEqual([...list.children].map(li => li.textContent), filled);
  page.operation.finish();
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
  page.context.profile = { experience: [{ company: "Google", title: "SRE", description: "Kept it up" }, { company: "Vitro", title: "Developer", description: "Built it | Ran it" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const [field] = await adapter.read();
  page.operation.start();
  await adapter.fill(field!, "2 entries", null);
  page.operation.finish();
  const rows = [...doc.querySelectorAll("#jobs > li")].map(li => [(li.querySelector(".company") as HTMLInputElement).value, (li.querySelector("textarea") as HTMLTextAreaElement).value]);
  // Google is not Acme's editor for naming Google in its text: it gets one of its own.
  assert.deepEqual(rows, [["Acme", "Moved services to Google Cloud"], ["Vitro", ""], ["Vitro", "Built it | Ran it"], ["Google", "Kept it up"]]);
  page.close();
});

test("a search list takes a pick only once its control was opened, and the value's short form is tried", async () => {
  const demo = {
    system: "demo", label: "Demo", pages: ["https://demo.example/*"],
    facts: [{ fact: "state", control: "#state", picker: { option: "#list > div", search: true }, shown: "#shown" }],
  };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input id="state"><div id="list"></div><div id="shown"></div></body></html>');
  const doc = page.document;
  const input = doc.getElementById("state") as HTMLInputElement;
  const list = doc.getElementById("list")!;
  // Paylocity's state list: it offers what is typed, by its code, but an
  // option picks only when the control was opened first.
  let open = false;
  input.addEventListener("mousedown", () => { open = true; });
  input.addEventListener("input", () => {
    list.innerHTML = "";
    for (const code of ["NJ", "NM", "NY"].filter(c => c.startsWith(input.value.toUpperCase()))) {
      const option = doc.createElement("div");
      option.textContent = code;
      option.addEventListener("click", () => {
        if (open) doc.getElementById("shown")!.textContent = code;
        list.innerHTML = "";
        open = false;
      });
      list.append(option);
    }
  });
  const adapter = createTableAdapter(demo, page.context)!;
  const [state] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(state!, "NJ | New Jersey", null), true);
  page.operation.finish();
  assert.equal(doc.getElementById("shown")!.textContent, "NJ");
  page.close();
});

test("a list that shows only a dash holds no answer, and is filled", async () => {
  const demo = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [], questions: [{ box: ".q", label: "label", control: "[role=combobox]", picker: { option: "#opts > li" } }] };
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><div class="q"><label>Text you?</label><div role="combobox"><div class="in">--</div></div></div><ul id="opts" hidden><li>Yes</li><li>No</li></ul></body></html>');
  const doc = page.document;
  const box = doc.querySelector("[role=combobox]")!;
  const opts = doc.getElementById("opts")!;
  box.addEventListener("click", () => { opts.hidden = false; });
  for (const li of opts.querySelectorAll("li")) li.addEventListener("click", () => { box.querySelector(".in")!.textContent = li.textContent; opts.hidden = true; });
  const adapter = createTableAdapter(demo, page.context)!;
  const [field] = await adapter.read();
  assert.equal(adapter.current(field!), "");
  page.operation.start();
  assert.equal(await adapter.fill(field!, "Yes", null), true);
  page.operation.finish();
  assert.equal(adapter.current(field!), "Yes");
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
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="f"><div class="q"><label>Authorized?</label><select><option value="0">No answer</option><option value="1">Yes, I am authorized</option><option value="2">No, I am not authorized</option></select></div></form></body></html>');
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
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="f"><div class="q"><label>Shift</label><select><option value="day">Day</option><option value="night">Night</option></select></div></form></body></html>');
  const demo = { system: "demo", label: "Demo", pages: ["https://*/*"], form: "#f", facts: [], questions: [{ box: ".q", label: "label", control: "select" }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const [field] = await adapter.read();
  assert.equal(adapter.current(field!), "Day");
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

test("an upload the page holds for a consent is acknowledged, then waited out", async () => {
  const demo = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], facts: [{ fact: "resume", control: "#file", confirm: "#agree", busy: "#reading" }] };
  assert.deepEqual(tableProblems(demo), []);
  assert.equal(tableProblems({ ...demo, facts: [{ ...demo.facts[0]!, confirm: true }] }).length, 1);
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input type="file" id="file"></body></html>');
  const doc = page.document;
  // The page asks first, and reads the file only once the consent is given.
  doc.getElementById("file")!.addEventListener("change", () => {
    setTimeout(() => doc.body.insertAdjacentHTML("beforeend", '<div role="dialog"><button id="agree">I Acknowledge</button></div>'), 300);
  });
  doc.addEventListener("click", (e) => {
    if ((e.target as Element).id !== "agree") return;
    doc.querySelector('[role="dialog"]')!.remove();
    doc.body.insertAdjacentHTML("beforeend", '<div id="reading">Scanning</div>');
    setTimeout(() => doc.getElementById("reading")!.remove(), 1000);
  });
  const g = globalThis as unknown as { DataTransfer?: unknown };
  const had = g.DataTransfer;
  g.DataTransfer = class { list: File[] = []; items = { add: (f: File) => this.list.push(f) }; get files() { return this.list; } };
  Object.defineProperty(doc.getElementById("file")!, "files", { writable: true, value: [] });
  const adapter = createTableAdapter(demo, page.context)!;
  const [resume] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(resume!, null, new page.window.File(["x"], "resume.pdf")), true);
  page.operation.finish();
  assert.equal(doc.querySelector('[role="dialog"]'), null, "the consent was not given");
  assert.equal(doc.getElementById("reading"), null, "the fill went on while the page was still reading");
  // A page that never asks: the upload is not taken.
  const quiet = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><input type="file" id="file"></body></html>');
  Object.defineProperty(quiet.document.getElementById("file")!, "files", { writable: true, value: [] });
  const unasked = createTableAdapter(demo, quiet.context)!;
  const [file] = await unasked.read();
  quiet.operation.start();
  assert.equal(await unasked.fill(file!, null, new quiet.window.File(["x"], "resume.pdf")), false);
  quiet.operation.finish();
  g.DataTransfer = had;
  quiet.close();
  page.close();
});

test("a list a fill could not answer is gone before the next list opens", async () => {
  // Two lists that draw their options in place and take a moment to close.
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="f">' +
    '<div class="q"><label>Veteran</label><input role="combobox" id="a"></div>' +
    '<div class="q"><label>Sponsorship</label><input role="combobox" id="b"></div></form></body></html>');
  const doc = page.document;
  const lists: Record<string, string[]> = { a: ["I am a protected veteran", "I choose not to disclose"], b: ["Yes", "No"] };
  for (const id of ["a", "b"]) {
    const input = doc.getElementById(id) as HTMLInputElement;
    input.addEventListener("click", () => setTimeout(() => doc.body.insertAdjacentHTML("beforeend", `<ul role="listbox" data-for="${id}">${lists[id]!.map((o) => `<li role="option">${o}</li>`).join("")}</ul>`), 100));
    input.addEventListener("keydown", (e) => { if ((e as KeyboardEvent).key === "Escape") setTimeout(() => doc.querySelector(`[data-for="${id}"]`)?.remove(), 500); });
  }
  doc.addEventListener("click", (e) => {
    const option = (e.target as Element).closest('[role="option"]');
    if (!option) return;
    const list = option.closest("ul")!;
    (doc.getElementById(list.getAttribute("data-for")!) as HTMLInputElement).value = option.textContent!;
    list.remove();
  });
  const demo = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], form: "#f", facts: [], questions: [{ box: ".q", label: "label", control: "input", picker: { option: 'ul[role="listbox"] [role="option"]' } }] };
  const adapter = createTableAdapter(demo, page.context)!;
  const [veteran, sponsorship] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(veteran!, "Purple", null), false);
  assert.equal(await adapter.fill(sponsorship!, "No", null), true);
  page.operation.finish();
  assert.equal((doc.getElementById("b") as HTMLInputElement).value, "No");
  page.close();
});

test("a form whose only shown control is a file input is not shown until its open reveals it", async () => {
  const t = { system: "x", label: "X", pages: ["https://x.example/*"], open: "a#apply", facts: [{ fact: "resume", control: "input#cv" }, { fact: "first_name", control: "input#first" }] };
  const page = jsdomPage("https://x.example/jobs/1", '<!doctype html><html><body><a id="apply" href="#form">Apply</a><div id="form"><div id="cvbox"><input type="file" id="cv"></div><input id="first"></div></body></html>');
  const box = page.document.getElementById("form")!;
  // jsdom lays nothing out: the box is hidden until the open is clicked.
  let shown = false;
  for (const el of [box, page.document.getElementById("cvbox")!, page.document.getElementById("first")!]) Object.defineProperty(el, "offsetParent", { configurable: true, get: () => (shown ? box.parentElement : null) });
  page.document.getElementById("apply")!.addEventListener("click", (e) => { e.preventDefault(); shown = true; });
  const adapter = createTableAdapter(t, page.context)!;
  const fields = await adapter.read();
  assert.equal(shown, true);
  assert.deepEqual(fields.map(f => f.fact), ["resume", "first_name"]);
  page.close();
});
