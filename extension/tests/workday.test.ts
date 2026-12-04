import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Window } from "happy-dom";
import { Operation } from "../runtime/operation";
import { createAdapter as workday } from "../adapters/workday.js";
import type { AdapterContext, FormField, Profile, ProfileRow } from "../adapters/types";

// Workday's widgets as they behaved on Walmart's form (walmart.wd504,
// observed live 2026-12-02) and as FIS's page reports captured them
// (fis.wd5, 2026-10-11). The markup is the captured markup, styling
// removed. Each widget renders a moment after it is acted on, as the page
// does, so a fill that does not wait for the page fails here.
//
// - A listbox opens on a click of its button into a ul[role=listbox]
//   portalled to the end of the body, named by aria-controls; its options
//   carry Workday ids as data-value, "Select One" an empty one. A click on
//   an option shows its text on the button and its id in the button's value.
//   Escape closes it.
// - A search picker opens a list of categories on a click of its input. It
//   filters on keystrokes, not on a value set whole: Enter searches what
//   was typed and replaces the list with "Search Results", or "No Items."
//   The same leaf can sit under two categories. A click on a leaf adds a
//   chip to the field; a single picker then closes.
//   A flat list (Walmart's Field of Study, 2026-12-03) instead takes a
//   search that names exactly one option on Enter: the chip shows and the
//   list closes, with no "Search Results".
// - A listbox in a newly added entry opens before its options arrive.
// - Add in a repeatable section appends an entry whose fields are numbered
//   by a running counter, not their position.
// - Ticking "I currently work here" removes the entry's end date.
const PAGE_URL = "https://walmart.wd504.myworkdayjobs.com/WalmartExternal/job/USA/Engineer_R-2688953-1/apply/applyManually";
// How long a widget takes to render what it was asked for.
const RENDER_MS = 15;
// Far below the adapter's 30 s wait: an answer nothing matches is reported
// without waiting one out.
const PROMPT_MS = 5000;
const root = fileURLToPath(new URL("../", import.meta.url));
const QUESTIONS = readFileSync(path.join(root, "tests/fixtures/workday-questionnaire.html"), "utf8");

const later = (fn: () => void) => setTimeout(fn, RENDER_MS);
const star = (required: boolean) => (required ? '<abbr aria-hidden="true">*</abbr>' : "");

const text = (prefix: string, name: string, label: string, required = false, value = "") =>
  `<div data-automation-id="formField-${name}" data-fkit-id="${prefix}--${name}"><label for="${prefix}--${name}"><span>${label}${star(required)}</span></label>` +
  `<div><input type="text" id="${prefix}--${name}" name="${name}" aria-required="${required}" value="${value}"></div></div>`;
const area = (prefix: string, name: string, label: string) =>
  `<div data-automation-id="formField-${name}" data-fkit-id="${prefix}--${name}"><label for="${prefix}--${name}">${label}</label>` +
  `<div><textarea id="${prefix}--${name}" aria-required="false"></textarea></div></div>`;
const listboxField = (prefix: string, name: string, label: string, required = false) =>
  `<div data-automation-id="formField-${name}" data-fkit-id="${prefix}--${name}"><label for="${prefix}--${name}"><span>${label}${star(required)}</span></label>` +
  `<div><button aria-haspopup="listbox" type="button" value="" aria-label="${label} Select One" name="${name}" id="${prefix}--${name}">Select One</button><input type="text" value=""></div></div>`;
const pickerField = (prefix: string, name: string, label: string, single: boolean) =>
  `<div data-automation-id="formField-${name}" data-fkit-id="${prefix}--${name}"><label for="${prefix}--${name}">${label}</label><div>` +
  `<div data-automation-id="multiSelectContainer" data-uxi-widget-type="multiselect"><div data-automation-id="multiselectInputContainer">` +
  `<div data-automation-id="chips"></div>` +
  `<input placeholder="Search" data-uxi-widget-type="selectinput" id="${prefix}--${name}" value="">` +
  `<div data-automation-id="promptAriaInstruction">0 items selected</div></div><span data-automation-id="promptIcon"></span>` +
  (single ? '<div data-automation-type="singleSelectPrompt" data-automation-id="responsiveMonikerPrompt"></div>' : "") +
  `</div></div></div>`;
const dateField = (prefix: string, name: string, label: string, parts: string[], required = false) =>
  `<div data-automation-id="formField-${name}" data-fkit-id="${prefix}--${name}"><fieldset><legend><label><span>${label}${star(required)}</span></label></legend>` +
  `<div><div id="${prefix}--${name}" role="group" data-automation-id="dateInputWrapper">` +
  parts
    .map((p) => `<div><div aria-hidden="true" data-automation-id="dateSection${p}-display">${p === "Year" ? "YYYY" : p === "Month" ? "MM" : "DD"}</div><input role="spinbutton" aria-label="${p}" id="${prefix}--${name}-dateSection${p}-input" data-automation-id="dateSection${p}-input" value=""></div>`)
    .join("<div>-</div>") +
  `</div></div></fieldset></div>`;
const checkbox = (prefix: string, name: string, label: string) =>
  `<div data-automation-id="formField-${name}" data-fkit-id="${prefix}--${name}"><label for="${prefix}--${name}">${label}</label>` +
  `<div><input id="${prefix}--${name}" type="checkbox" aria-checked="false" name="${name}" aria-required="false"></div></div>`;

function setup(body: string, profile: Profile = {}) {
  const window = new Window({ url: PAGE_URL });
  const doc = window.document as unknown as Document;
  doc.body.innerHTML = body;
  for (const key of ["window", "document", "location", "Node", "HTMLElement", "HTMLInputElement", "HTMLTextAreaElement", "Event", "MouseEvent", "KeyboardEvent", "InputEvent", "FocusEvent", "CustomEvent", "CSS", "DataTransfer", "File"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: key === "window" ? window : Reflect.get(window, key) });
  }
  const operation = new Operation(() => window.location.href, () => {});
  const context: AdapterContext = { operation, profile, getPublicJson: async () => ({ ok: false }) };
  operation.start();
  return { window, doc, operation, context, adapter: workday(context)!, close: async () => { operation.finish(); await window.happyDOM.close(); } };
}

// ---- the widgets' behaviour ---------------------------------------------------

let listIds = 0;
function wireListbox(doc: Document, button: HTMLButtonElement, options: string[], { lazy = false } = {}) {
  let portal: HTMLElement | null = null;
  const close = () => {
    portal?.remove();
    portal = null;
    button.setAttribute("aria-expanded", "false");
    button.removeAttribute("aria-controls");
  };
  button.addEventListener("click", () => {
    if (portal) return close();
    later(() => {
      const id = `listbox-${++listIds}`;
      portal = doc.createElement("div");
      portal.setAttribute("data-behavior-click-outside-close", "topmost");
      portal.innerHTML =
        `<div visibility="opened"><ul role="listbox" tabindex="-1" id="${id}"><li data-value="" role="option"><div>Select One</div></li></ul></div>`;
      const list = portal.querySelector("ul")!;
      const fillOptions = () => {
        if (!portal) return;
        list.insertAdjacentHTML("beforeend", options.map((o, n) => `<li data-value="wid${n}" role="option"><div>${o}</div></li>`).join(""));
        wireOptions();
      };
      if (lazy) setTimeout(fillOptions, RENDER_MS * 4);
      else fillOptions();
      doc.body.append(portal);
      button.setAttribute("aria-expanded", "true");
      button.setAttribute("aria-controls", id);
    });
  });
  function wireOptions() {
      for (const li of portal!.querySelectorAll('li[role="option"]')) {
        li.addEventListener("click", () => {
          const chosen = li.textContent!;
          later(() => {
            button.textContent = chosen;
            button.setAttribute("value", li.getAttribute("data-value")!);
            button.setAttribute("aria-label", `${chosen} Required`);
          });
          close();
        });
      }
  }
  doc.addEventListener("keydown", (event) => {
    if ((event as KeyboardEvent).key === "Escape" && portal) close();
  });
}

function wirePicker(doc: Document, box: Element, tree: Record<string, string[]>, { flat = false } = {}) {
  const input = box.querySelector("input")!;
  const chips = box.querySelector('[data-automation-id="chips"]')!;
  const single = !!box.querySelector('[data-automation-type="singleSelectPrompt"]');
  let popup: HTMLElement | null = null;
  let typed = "";
  const close = () => {
    popup?.remove();
    popup = null;
  };
  const leaf = (t: string) => `<div data-automation-id="promptLeafNode"><div data-automation-id="promptOption" data-automation-label="${t}">${t}</div></div>`;
  const addChip = (t: string) =>
    chips.insertAdjacentHTML(
      "beforeend",
      `<ul role="listbox" aria-label="items selected"><li role="option" aria-label="${t}, press delete to clear value"><div data-automation-id="selectedItem" title="${t}"><p data-automation-id="promptOption" data-automation-label="${t}">${t}</p></div></li></ul>`,
    );
  const wireLeaves = () => {
    for (const option of popup!.querySelectorAll('[data-automation-id="promptLeafNode"] [data-automation-id="promptOption"]')) {
      option.addEventListener("click", () => {
        const t = option.getAttribute("data-automation-label")!;
        later(() => {
          addChip(t);
          if (single) close();
        });
      });
    }
  };
  input.addEventListener("click", () => {
    close();
    later(() => {
      popup = doc.createElement("div");
      popup.setAttribute("data-automation-activepopup", "true");
      popup.innerHTML = `<div data-automation-id="activeListContainer">${Object.keys(tree)
        .map((c) => `<div data-automation-id="menuItem"><div data-automation-id="promptOption" data-automation-label="${c}">${c}</div><span>›</span></div>`)
        .join("")}</div>`;
      doc.body.append(popup);
    });
  });
  // The search reads what was typed, key by key.
  input.addEventListener("input", (event) => {
    const e = event as InputEvent;
    if (e.inputType === "insertText") typed += e.data || "";
    else typed = "";
  });
  input.addEventListener("keydown", (event) => {
    if ((event as KeyboardEvent).key !== "Enter" || !popup) return;
    const query = typed.toLowerCase();
    later(() => {
      if (!popup) return;
      const hits = Object.values(tree).flat().filter((t) => query && t.toLowerCase().includes(query));
      const only = hits.length === 1 ? hits[0]! : null;
      if (flat && only && only.toLowerCase() === query) {
        addChip(only);
        close();
        return;
      }
      popup.innerHTML = `<div data-automation-id="activeListContainer">${hits.length ? `<div>Search Results</div>${hits.map(leaf).join("")}` : "<div>No Items.</div>"}</div>`;
      wireLeaves();
    });
  });
  doc.addEventListener("keydown", (event) => {
    if ((event as KeyboardEvent).key === "Escape") close();
  });
}

function wireUpload(box: Element) {
  const input = box.querySelector('input[type="file"]') as HTMLInputElement;
  input.addEventListener("change", () => {
    const name = input.files?.[0]?.name;
    if (!name) return;
    later(() => {
      box.querySelector('[data-automation-id="attachments-FileUpload"]')!.insertAdjacentHTML(
        "beforeend",
        `<div data-automation-id="file-upload-item"><div data-automation-id="file-upload-item-name">${name}</div><div data-automation-id="file-upload-successful">Successfully Uploaded!</div></div>`,
      );
    });
  });
}

// ---- pages ---------------------------------------------------------------------------

const RESUME =
  `<div role="group" aria-labelledby="Resume/CV-section"><h4 id="Resume/CV-section">Resume/CV</h4><div data-fkit-id="resumeAttachments--null">` +
  `<div data-automation-id="formField-" data-fkit-id="resumeAttachments--attachments"><label id="label9"><span>Upload a file (5MB max)<abbr aria-hidden="true">*</abbr></span></label>` +
  `<div><div data-automation-id="attachments-FileUpload" aria-labelledby="label9"><div data-automation-id="file-upload-drop-zone"><button type="button" data-automation-id="select-files" id="resumeAttachments--attachments">Select files</button></div>` +
  `<input data-automation-id="file-upload-input-ref" type="file" multiple=""></div></div></div></div></div>`;
const FOOTER = (label: string) =>
  `<div data-automation-id="pageFooter"><button data-automation-id="pageFooterBackButton">Back</button><button data-automation-id="pageFooterNextButton">${label}</button></div>`;

// Walmart's My Information page, with FIS's resume section.
function myInformation(profile: Profile = {}) {
  const page = setup(
    `<div data-automation-id="signInContent">${text("signIn", "email", "Email Address", true)}</div>` +
      `<div id="mainContent"><main><div data-automation-id="applyFlowPage">` +
      pickerField("source", "source", "How Did You Hear About Us?", false).replace("</label>", "<abbr aria-hidden=\"true\">*</abbr></label>") +
      listboxField("country", "country", "Country", true) +
      text("name", "legalName--firstName", "First Name", true) +
      text("name", "legalName--lastName", "Last Name", true) +
      checkbox("name", "preferredCheck", "I have a preferred name") +
      text("address", "addressLine1", "Address Line 1", true) +
      listboxField("address", "countryRegion", "State", true) +
      listboxField("phoneNumber", "phoneType", "Phone Device Type", true) +
      pickerField("phoneNumber", "countryPhoneCode", "Country Phone Code", true) +
      text("phoneNumber", "phoneNumber", "Phone Number", true) +
      text("phoneNumber", "extension", "Phone Extension") +
      RESUME +
      FOOTER("Save and Continue") +
      `</div></main></div>`,
    profile,
  );
  const { doc } = page;
  wirePicker(doc, doc.querySelector('[data-automation-id="formField-source"]')!, {
    "Job Board": ["Indeed", "LinkedIn"],
    "Social Media": ["Facebook", "LinkedIn"],
    Other: ["Other"],
  });
  wirePicker(doc, doc.querySelector('[data-automation-id="formField-countryPhoneCode"]')!, { Countries: ["Canada (+1)", "United States of America (+1)"] });
  wireListbox(doc, doc.getElementById("country--country") as HTMLButtonElement, ["Canada", "United States of America"]);
  wireListbox(doc, doc.getElementById("address--countryRegion") as HTMLButtonElement, ["New Jersey", "New York"]);
  wireListbox(doc, doc.getElementById("phoneNumber--phoneType") as HTMLButtonElement, ["Home", "Mobile"]);
  wireUpload(doc.querySelector('[data-automation-id="formField-"]')!);
  return page;
}

const byKey = (fields: FormField[], key: string) => {
  const f = fields.find((x) => x.key === key);
  assert.ok(f, `${key} not read: ${fields.map((x) => x.key).join(", ")}`);
  return f;
};

test("the page's fields carry the facts their names hold, and the account form is not one of them", async () => {
  const { adapter, close } = myInformation();
  const fields = await adapter.read();
  const facts = Object.fromEntries(fields.map((f) => [f.key, f.fact ?? null]));
  assert.deepEqual(facts, {
    source: "referral_source",
    country: "country",
    "legalName--firstName": "first_name",
    "legalName--lastName": "last_name",
    preferredCheck: null,
    addressLine1: "address",
    countryRegion: "state",
    phoneType: "phone_type",
    countryPhoneCode: "phone_country",
    phoneNumber: "phone_digits",
    extension: null,
    resume: "resume",
  });
  const country = byKey(fields, "country");
  assert.deepEqual([country.kind, country.required, country.label], ["select", true, "Country"]);
  // Read off the open menu, "Select One" aside.
  assert.deepEqual(country.options, ["Canada", "United States of America"]);
  assert.equal(byKey(fields, "source").label, "How Did You Hear About Us?");
  assert.equal(byKey(fields, "source").required, true);
  // One resume field, named by its section; no second "Upload a file".
  const files = fields.filter((f) => f.kind === "file");
  assert.deepEqual(files.map((f) => [f.key, f.label, f.required]), [["resume", "Resume/CV", true]]);
  // The person's own: the extension and the preferred-name switch.
  assert.equal(byKey(fields, "extension")._person, true);
  assert.equal(byKey(fields, "preferredCheck")._person, true);
  await close();
});

test("How Did You Hear About Us? is searched, and the first LinkedIn result taken", async () => {
  const { adapter, doc, close } = myInformation();
  const source = byKey(await adapter.read(), "source");
  assert.equal(await adapter.fill(source, "LinkedIn", null), true);
  assert.equal(adapter.current(source), "LinkedIn");
  assert.deepEqual(source._trace, ["LinkedIn: results:2", "chose LinkedIn"]);
  assert.equal(doc.querySelectorAll('[data-automation-id="selectedItem"]').length, 1, "one chip, though LinkedIn is listed twice");
  assert.equal(doc.querySelector('[data-automation-activepopup="true"]'), null, "the prompt is closed");
  await close();
});

test("a search that names nothing is reported unfilled at once, with what it offered for the model", { timeout: PROMPT_MS }, async () => {
  const { adapter, doc, close } = myInformation();
  const source = byKey(await adapter.read(), "source");
  // "Link" finds LinkedIn, which is not "Link"; "Glassdoor" finds nothing.
  assert.equal(await adapter.fill(source, "Link | Glassdoor", null), false);
  assert.equal(adapter.current(source), "");
  assert.deepEqual(source._trace, ["Link: results:2 none match", "Glassdoor: results:0 none match"]);
  assert.deepEqual(source._seen, ["LinkedIn"]);
  assert.equal(doc.querySelector('[data-automation-activepopup="true"]'), null, "the prompt is closed");
  await close();
});

test("the phone's country code is searched by the person's country, and the extension is never filled", async () => {
  const { adapter, doc, close } = myInformation();
  const fields = await adapter.read();
  const code = byKey(fields, "countryPhoneCode");
  assert.equal(await adapter.fill(code, "US", null), true);
  assert.equal(adapter.current(code), "United States of America (+1)");
  const extension = byKey(fields, "extension");
  assert.equal(await adapter.fill(extension, "(814) 441-0134", null), false);
  assert.equal((doc.getElementById("phoneNumber--extension") as HTMLInputElement).value, "");
  assert.deepEqual(extension._trace, ["left to the person"]);
  await close();
});

test("a listbox takes the option an answer names, and shows its text rather than its id", async () => {
  const { adapter, close } = myInformation();
  const fields = await adapter.read();
  const country = byKey(fields, "country");
  // A two-letter country is offered by its name.
  assert.equal(await adapter.fill(country, "US", null), true);
  assert.equal(adapter.current(country), "United States of America");
  const state = byKey(fields, "countryRegion");
  // The profile's state offers its abbreviation and its name.
  assert.equal(await adapter.fill(state, "NJ | New Jersey", null), true);
  assert.equal(adapter.current(state), "New Jersey");
  assert.deepEqual(state._trace, ["options:2", "chose New Jersey"]);
  await close();
});

test("a listbox with no option the answer names closes at once, unfilled", { timeout: PROMPT_MS }, async () => {
  const { adapter, doc, close } = myInformation();
  const phoneType = byKey(await adapter.read(), "phoneType");
  assert.equal(await adapter.fill(phoneType, "Pager", null), false);
  assert.equal(adapter.current(phoneType), "");
  assert.deepEqual(phoneType._trace, ["options:2", "no option matches"]);
  assert.equal(doc.querySelector('ul[role="listbox"]'), null, "the menu is closed");
  assert.equal(doc.getElementById("phoneNumber--phoneType")!.getAttribute("aria-expanded"), "false");
  await close();
});

test("text is typed and read back, the resume uploaded once its name is listed", async () => {
  const { adapter, close } = myInformation();
  const fields = await adapter.read();
  const first = byKey(fields, "legalName--firstName");
  assert.equal(await adapter.fill(first, "Ada", null), true);
  assert.equal(adapter.current(first), "Ada");
  const resume = byKey(fields, "resume");
  const file = new File(["%PDF-1.4"], "resume.pdf", { type: "application/pdf" });
  assert.equal(await adapter.fill(resume, null, file), true);
  assert.equal(adapter.current(resume), "resume.pdf");
  await close();
});

test("Next is the footer's forward button until the Review page, where it is Submit", async () => {
  const { adapter, doc, close } = myInformation();
  assert.equal(adapter.nextButton!()?.textContent, "Save and Continue");
  assert.equal(adapter.submitButton(), null);
  assert.equal(adapter.ready(), true);
  doc.querySelector("main")!.innerHTML = `<div data-automation-id="applyFlowReviewPage"><h3>Review</h3></div>${FOOTER("Submit")}`;
  assert.equal(adapter.nextButton!(), null);
  assert.equal(adapter.submitButton()?.textContent, "Submit");
  assert.equal(adapter.ready(), false);
  assert.deepEqual(await adapter.read(), []);
  await close();
});

test("the page's refusals are its field alerts", async () => {
  const { adapter, doc, close } = myInformation();
  assert.deepEqual(adapter.errors!(), []);
  doc.querySelector('[data-automation-id="formField-legalName--firstName"] div')!.insertAdjacentHTML(
    "beforeend",
    '<p data-automation-id="inputAlert"><span>Error: </span>The field First Name is required and must have a value.</p>',
  );
  assert.deepEqual(adapter.errors!(), ["The field First Name is required and must have a value."]);
  await close();
});

// FIS's Self Identify page (report, 2026-10-11).
function selfIdentify() {
  const page = setup(
    `<main><div lang="en-US">` +
      text("selfIdentifiedDisabilityData", "name", "Name", true) +
      dateField("selfIdentifiedDisabilityData", "dateSignedOn", "Date", ["Month", "Day", "Year"], true) +
      `<div data-automation-id="formField-disabilityStatus" data-fkit-id="selfIdentifiedDisabilityData--disabilityStatus"><fieldset><legend><label><span>Please check one of the boxes below:<abbr aria-hidden="true">*</abbr></span></label></legend>` +
      `<div><fieldset data-automation-id="disabilityStatus-CheckboxGroup" aria-required="true"><div role="grid">` +
      [
        ["a", "Yes, I have a disability, or have had one in the past"],
        ["b", "No, I do not have a disability and have not had one in the past"],
        ["c", "I do not want to answer"],
      ]
        .map(([id, label]) => `<div role="row"><div role="cell"><input id="${id}-disabilityStatus" type="checkbox" aria-checked="false" aria-required="true"><label for="${id}-disabilityStatus">${label}</label></div></div>`)
        .join("") +
      `</div></fieldset></div></fieldset></div>` +
      FOOTER("Save and Continue") +
      `</div></main>`,
  );
  return page;
}

test("the date signed takes today's month, day and year, each in its own box", async () => {
  const { adapter, doc, close } = selfIdentify();
  const fields = await adapter.read();
  const date = byKey(fields, "dateSignedOn");
  assert.deepEqual([date.kind, date.fact, date.required], ["date", "today", true]);
  assert.equal(byKey(fields, "name").fact, "full_name");
  assert.equal(await adapter.fill(date, "2026-12-01", null), true);
  const part = (p: string) => (doc.getElementById(`selfIdentifiedDisabilityData--dateSignedOn-dateSection${p}-input`) as HTMLInputElement).value;
  assert.deepEqual([part("Month"), part("Day"), part("Year")], ["12", "1", "2026"]);
  assert.equal(adapter.current(date), "2026-12-01");
  await close();
});

test("the disability boxes are one answer: the one named is ticked and any other unticked", async () => {
  const { adapter, doc, close } = selfIdentify();
  const status = byKey(await adapter.read(), "disabilityStatus");
  assert.deepEqual([status.kind, status.fact], ["select", "disability"]);
  assert.equal(status.options.length, 3);
  (doc.getElementById("a-disabilityStatus") as HTMLInputElement).click();
  assert.equal(await adapter.fill(status, "I do not want to answer", null), true);
  assert.equal(adapter.current(status), "I do not want to answer");
  await close();
});

// FIS's Application Questions page: each question's label is rich text in a
// legend, its field named by the question's Workday id.
test("a questionnaire question is a choice of the options its menu shows, answered by text, never by id", async () => {
  const page = setup(`<main>${QUESTIONS}</main>`);
  const { doc, adapter, close } = page;
  for (const button of doc.querySelectorAll('button[aria-haspopup="listbox"]')) wireListbox(doc, button as HTMLButtonElement, ["Yes", "No"]);
  const fields = await adapter.read();
  const sponsorship = fields.find((f) => /require sponsorship/.test(f.label))!;
  assert.ok(sponsorship, fields.map((f) => f.label).join(" / "));
  assert.match(sponsorship.key, /^[0-9a-f]{32}$/);
  assert.deepEqual([sponsorship.kind, sponsorship.required, sponsorship.fact], ["select", true, null]);
  assert.deepEqual(sponsorship.options, ["Yes", "No"]);
  assert.equal(adapter.current(sponsorship), "");
  assert.equal(await adapter.fill(sponsorship, "No", null), true);
  assert.equal(adapter.current(sponsorship), "No");
  await close();
});

// ---- repeatable sections ---------------------------------------------------------------

// FIS's My Experience page with its sections empty: Add appends an entry
// whose fields are numbered from a running counter.
function myExperience(profile: Profile, existing = "") {
  const page = setup(
    `<main><div data-automation-id="applyFlowMyExpPage">` +
      `<div role="group" aria-labelledby="Work-Experience-section"><h4 id="Work-Experience-section">Work Experience</h4><div data-entries="">${existing}</div><div><button data-automation-id="add-button">Add</button></div></div>` +
      `<div role="group" aria-labelledby="Education-section"><h4 id="Education-section">Education</h4><div data-entries=""></div><div><button data-automation-id="add-button">Add</button></div></div>` +
      `<div role="group" aria-labelledby="Skills-section"><h4 id="Skills-section">Skills</h4>${pickerField("skills", "skills", "Type to Add Skills", false)}</div>` +
      RESUME +
      FOOTER("Save and Continue") +
      `</div></main>`,
    profile,
  );
  const { doc } = page;
  let counter = 6;
  const experience = (c: number, n: number) =>
    `<div role="group" aria-labelledby="Work-Experience-${n}-panel"><div><h5 id="Work-Experience-${n}-panel">Work Experience ${n}</h5><button>Delete</button></div><div data-fkit-id="workExperience-${c}--null">` +
    text(`workExperience-${c}`, "jobTitle", "Job Title", true) +
    text(`workExperience-${c}`, "companyName", "Company", true) +
    text(`workExperience-${c}`, "location", "Location") +
    checkbox(`workExperience-${c}`, "currentlyWorkHere", "I currently work here") +
    dateField(`workExperience-${c}`, "startDate", "From", ["Month", "Year"], true) +
    dateField(`workExperience-${c}`, "endDate", "To", ["Month", "Year"], true) +
    area(`workExperience-${c}`, "roleDescription", "Role Description") +
    `</div></div>`;
  const education = (c: number, n: number) =>
    `<div role="group" aria-labelledby="Education-${n}-panel"><div><h5 id="Education-${n}-panel">Education ${n}</h5><button>Delete</button></div><div data-fkit-id="education-${c}--null">` +
    text(`education-${c}`, "schoolName", "School or University", true) +
    listboxField(`education-${c}`, "degree", "Degree", true) +
    pickerField(`education-${c}`, "fieldOfStudy", "Field of Study", true) +
    text(`education-${c}`, "gradeAverage", "Overall Result (GPA)") +
    dateField(`education-${c}`, "firstYearAttended", "From", ["Year"]) +
    dateField(`education-${c}`, "lastYearAttended", "To (Actual or Expected)", ["Year"]) +
    `</div></div>`;
  const wireEntry = (entry: Element) => {
    const current = entry.querySelector('[data-automation-id="formField-currentlyWorkHere"] input') as HTMLInputElement | null;
    current?.addEventListener("click", () => {
      current.setAttribute("aria-checked", String(current.checked));
      later(() => entry.querySelector('[data-automation-id="formField-endDate"]')?.remove());
    });
    const degree = entry.querySelector('[data-automation-id="formField-degree"] button') as HTMLButtonElement | null;
    if (degree) wireListbox(doc, degree, ["High School Diploma", "Associates", "Bachelors", "Masters"], { lazy: true });
    const study = entry.querySelector('[data-automation-id="formField-fieldOfStudy"]');
    if (study) wirePicker(doc, study, { Fields: ["Computer Engineering", "Computer Science", "Mathematics"] }, { flat: true });
  };
  for (const [heading, build] of [["Work-Experience-section", experience], ["Education-section", education]] as const) {
    const section = doc.querySelector(`[aria-labelledby="${heading}"]`)!;
    const add = section.querySelector('[data-automation-id="add-button"]') as HTMLButtonElement;
    add.addEventListener("click", () => {
      later(() => {
        const list = section.querySelector("[data-entries]")!;
        const n = list.children.length + 1;
        list.insertAdjacentHTML("beforeend", build(counter, n));
        counter += 29;
        wireEntry(list.lastElementChild!);
        add.textContent = "Add Another";
      });
    });
  }
  for (const entry of doc.querySelectorAll('[aria-labelledby$="-panel"]')) wireEntry(entry);
  return page;
}

const ROLES: ProfileRow[] = [
    { company: "Loop", title: "Software Engineer", location: "New York, NY", start: "July 2026", current: true, description: "Billing | payments" },
    { company: "Penn State THON", title: "Special Projects Developer", start: "May 2025", end: "May 2026" },
];
const PROFILE: Profile = {
  experience: ROLES,
  education: [{ school: "The Pennsylvania State University | Penn State", degree: "Bachelor of Science | Bachelor's | BS", field: "Computer Science", gpa: "3.5", start: "August 2022", end: "May 2026" }],
};

test("each work experience is added once and filled from its row, a current job without an end", async () => {
  const { adapter, doc, close } = myExperience(PROFILE);
  const fields = await adapter.read();
  const experience = byKey(fields, "experience");
  assert.deepEqual([experience.kind, experience.fact, experience.label], ["group", "experience", "Work Experience"]);
  // No entry's fields are read as the page's own.
  assert.ok(!fields.some((f) => /jobTitle|companyName/.test(f.key)));
  assert.equal(adapter.current(experience), "");
  assert.equal(await adapter.fill(experience, "2 entries", null), true, (experience._trace || []).join("\n"));
  const value = (id: string) => (doc.getElementById(id) as HTMLInputElement).value;
  // Numbered 6 and 35 by the page, entries 1 and 2 by position.
  assert.deepEqual([value("workExperience-6--companyName"), value("workExperience-35--companyName")], ["Loop", "Penn State THON"]);
  assert.equal((doc.getElementById("workExperience-6--currentlyWorkHere") as HTMLInputElement).checked, true);
  assert.equal(doc.getElementById("workExperience-6--endDate"), null);
  assert.deepEqual([value("workExperience-6--startDate-dateSectionMonth-input"), value("workExperience-6--startDate-dateSectionYear-input")], ["7", "2026"]);
  assert.deepEqual([value("workExperience-35--endDate-dateSectionMonth-input"), value("workExperience-35--endDate-dateSectionYear-input")], ["5", "2026"]);
  // The description whole, its "|" included.
  assert.equal(value("workExperience-6--roleDescription"), "Billing | payments");
  assert.equal(adapter.current(experience), "2 entries");
  // Filled again, nothing is added twice.
  assert.equal(await adapter.fill(experience, "2 entries", null), true);
  assert.equal(doc.querySelectorAll('[aria-labelledby^="Work-Experience-"][aria-labelledby$="-panel"]').length, 2);
  await close();
});

test("an entry already on the page is completed, not added again", async () => {
  const existing =
    `<div role="group" aria-labelledby="Work-Experience-1-panel"><div><h5 id="Work-Experience-1-panel">Work Experience 1</h5></div><div data-fkit-id="workExperience-2--null">` +
    text("workExperience-2", "jobTitle", "Job Title", true, "Special Projects Developer") +
    text("workExperience-2", "companyName", "Company", true, "Penn State THON") +
    dateField("workExperience-2", "startDate", "From", ["Month", "Year"], true) +
    `</div></div>`;
  const { adapter, doc, close } = myExperience({ experience: [ROLES[1]!] }, existing);
  const experience = byKey(await adapter.read(), "experience");
  // Its start date is blank, so the section is not answered yet.
  assert.equal(adapter.current(experience), "");
  assert.equal(await adapter.fill(experience, "1 entry", null), true, (experience._trace || []).join("\n"));
  assert.equal(doc.querySelectorAll('[aria-labelledby$="-panel"]').length, 1);
  assert.equal((doc.getElementById("workExperience-2--startDate-dateSectionYear-input") as HTMLInputElement).value, "2025");
  assert.ok(experience._trace!.includes("experience 1 companyName: kept"));
  await close();
});

test("education takes its school's first name, Bachelors once the options load, its field of study by search, and its years alone", async () => {
  const { adapter, doc, close } = myExperience(PROFILE);
  const education = byKey(await adapter.read(), "education");
  assert.equal(await adapter.fill(education, "1 entry", null), true, (education._trace || []).join("\n"));
  const at = (id: string) => doc.getElementById(id) as HTMLInputElement;
  assert.equal(at("education-6--schoolName").value, "The Pennsylvania State University");
  assert.equal(at("education-6--degree").textContent, "Bachelors");
  assert.equal(doc.querySelector('[data-fkit-id="education-6--fieldOfStudy"] [data-automation-id="selectedItem"]')?.getAttribute("title"), "Computer Science");
  assert.equal(at("education-6--gradeAverage").value, "3.5");
  assert.equal(at("education-6--firstYearAttended-dateSectionYear-input").value, "2022");
  assert.equal(at("education-6--lastYearAttended-dateSectionYear-input").value, "2026");
  assert.equal(adapter.current(education), "1 entry");
  await close();
});

test("skills take every answer given; a section with no profile rows is left alone", async () => {
  const { adapter, doc, close } = myExperience({});
  const fields = await adapter.read();
  const skills = byKey(fields, "skills");
  assert.equal(skills.kind, "multiselect");
  wirePicker(doc, doc.querySelector('[data-automation-id="formField-skills"]')!, { Languages: ["Python", "TypeScript"] });
  assert.equal(await adapter.fill(skills, "Python | TypeScript", null), true);
  assert.equal(adapter.current(skills), "Python | TypeScript");
  const experience = byKey(fields, "experience");
  assert.equal(await adapter.fill(experience, "", null), false);
  assert.deepEqual(experience._trace, ["no experience in the profile"]);
  assert.equal(doc.querySelectorAll('[aria-labelledby$="-panel"]').length, 0);
  await close();
});

test("LinkedIn is written as www.linkedin.com/in/<handle>, the form Workday accepts", async () => {
  const { adapter, doc, close } = setup(
    `<div id="mainContent"><main>${text("socialNetworkAccounts", "linkedInAccount", "LinkedIn")}</main></div>`,
  );
  const linkedIn = byKey(await adapter.read(), "linkedInAccount");
  assert.equal(await adapter.fill(linkedIn, "https://linkedin.com/in/kanishk-sachdev/", null), true);
  assert.equal((doc.getElementById("socialNetworkAccounts--linkedInAccount") as HTMLInputElement).value, "https://www.linkedin.com/in/kanishk-sachdev");
  await close();
});
