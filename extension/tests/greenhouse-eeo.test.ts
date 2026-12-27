import { test } from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";
import { Operation } from "../runtime/operation";
import { createAdapter as greenhouse } from "../adapters/greenhouse.js";
import type { AdapterContext } from "../adapters/types";

// StubHub's EU form (job-boards.eu.greenhouse.io/stubhubinc/jobs/5048778101)
// as its widgets behaved on 2026-12-02. A select opens only on a press of
// its value box, mousedown then mouseup, and never on a click, a focus and
// mousedown, or ArrowDown; its options carry react-select-<id>-option-N ids
// and a click takes one; Escape closes it. Answering "Are you
// Hispanic/Latino?" with No adds "Please identify your race". A file put on
// the resume input replaces the input with the file's name.
const URL = "https://job-boards.eu.greenhouse.io/stubhubinc/jobs/5048778101";

function select(doc: Document, id: string, label: string, options: string[], onChoose?: (text: string) => void): HTMLElement {
  const wrap = doc.createElement("div");
  wrap.innerHTML =
    `<label id="${id}-label" for="${id}">${label}</label>` +
    `<div class="select-shell"><div class="select__control"><div class="select__value-container">` +
    `<div class="select__placeholder">Select...</div><input id="${id}" class="select__input" aria-expanded="false"></div></div></div>`;
  const shell = wrap.querySelector(".select-shell")!;
  const box = wrap.querySelector(".select__value-container")!;
  const input = wrap.querySelector("input")!;
  let pressed = false;
  const close = () => {
    shell.querySelector(".select__menu")?.remove();
    input.setAttribute("aria-expanded", "false");
  };
  box.addEventListener("mousedown", () => { pressed = true; });
  box.addEventListener("click", () => { pressed = false; });
  box.addEventListener("mouseup", () => {
    if (!pressed) return;
    pressed = false;
    if (input.getAttribute("aria-expanded") === "true") return close();
    const menu = doc.createElement("div");
    menu.className = "select__menu";
    options.forEach((text, n) => {
      const option = doc.createElement("div");
      option.className = "select__option";
      option.id = `react-select-${id}-option-${n}`;
      option.textContent = text;
      option.addEventListener("click", () => {
        box.querySelector(".select__placeholder, .select__single-value")?.remove();
        const value = doc.createElement("div");
        value.className = "select__single-value";
        value.textContent = text;
        box.prepend(value);
        close();
        onChoose?.(text);
      });
      menu.append(option);
    });
    shell.append(menu);
    input.setAttribute("aria-expanded", "true");
  });
  input.addEventListener("keydown", (event) => { if ((event as KeyboardEvent).key === "Escape") close(); });
  return wrap;
}

function stubhub() {
  const window = new Window({ url: URL });
  const doc = window.document as unknown as Document;
  doc.body.innerHTML =
    '<form id="application-form">' +
    '<label for="first_name">First Name</label><input id="first_name">' +
    '<div role="group" aria-labelledby="upload-label-resume" aria-required="true" class="file-upload">' +
    '<div id="upload-label-resume" class="label upload-label">Resume/CV<span class="required">*</span></div>' +
    '<div class="file-upload__wrapper"><button type="button">Attach</button>' +
    '<label class="visually-hidden" for="resume">Attach</label><input id="resume" class="visually-hidden" type="file"></div></div>' +
    '<div id="eeo"></div></form>';
  const eeo = doc.getElementById("eeo")!;
  eeo.append(select(doc, "gender", "Gender", ["Male", "Female", "Decline To Self Identify"]));
  eeo.append(select(doc, "hispanic_ethnicity", "Are you Hispanic/Latino?", ["Yes", "No", "Decline To Self Identify"], (text) => {
    if (text === "No" && !doc.getElementById("race")) {
      eeo.append(select(doc, "race", "Please identify your race", ["American Indian or Alaskan Native", "Asian", "Black or African American", "White", "Two or More Races", "Decline To Self Identify"]));
    }
  }));
  const resume = doc.getElementById("resume") as HTMLInputElement;
  resume.addEventListener("change", () => {
    const name = resume.files?.[0]?.name;
    if (!name) return;
    resume.closest(".file-upload__wrapper")!.innerHTML = `<div class="file-upload__filename"><p>${name}</p><button type="button" aria-label="Remove file"></button></div>`;
  });
  for (const key of ["window", "document", "location", "Node", "HTMLElement", "HTMLInputElement", "HTMLTextAreaElement", "Event", "MouseEvent", "KeyboardEvent", "InputEvent", "FocusEvent", "CustomEvent", "CSS", "DataTransfer", "File"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: key === "window" ? window : Reflect.get(window, key) });
  }
  const operation = new Operation(() => window.location.href, () => {});
  const asked: string[] = [];
  const context: AdapterContext = {
    operation,
    profile: {},
    getPublicJson: async (url: string) => {
      asked.push(url);
      return { ok: false };
    },
  };
  return { window, doc, context, operation, asked };
}

test("an EU board's questions come from the one boards API", async () => {
  const { window, context, asked } = stubhub();
  await greenhouse(context).read();
  assert.deepEqual(asked, ["https://boards-api.greenhouse.io/v1/boards/stubhubinc/jobs/5048778101?questions=true"]);
  await window.happyDOM.close();
});

test("the resume is its upload group's question, read off the page, and taken once its name shows", async () => {
  const { window, context, operation } = stubhub();
  const adapter = greenhouse(context);
  const fields = await adapter.read();
  const resume = fields.find((f) => f.kind === "file")!;
  assert.deepEqual([resume.key, resume.label, resume.required], ["resume", "Resume/CV", true]);
  assert.ok(!fields.some((f) => f.label === "Attach"), "the Attach button is not a question");
  operation.start();
  const file = new File(["%PDF-1.4"], "resume.pdf", { type: "application/pdf" });
  assert.equal(await adapter.fill(resume, null, file), true);
  assert.equal(adapter.current(resume), "resume.pdf");
  operation.finish();
  await window.happyDOM.close();
});

test("a select the API does not list offers the options its menu shows, and is answered by them", async () => {
  const { window, context, operation } = stubhub();
  const adapter = greenhouse(context);
  const fields = await adapter.read();
  const gender = fields.find((f) => f.key === "gender")!;
  assert.deepEqual(gender.options, ["Male", "Female", "Decline To Self Identify"]);
  operation.start();
  assert.equal(await adapter.fill(gender, "Male", null), true);
  assert.equal(adapter.current(gender), "Male");
  operation.finish();
  await window.happyDOM.close();
});

test("race, shown once Hispanic/Latino is answered, takes the alternative it offers", async () => {
  const { window, context, operation } = stubhub();
  const adapter = greenhouse(context);
  operation.start();
  const hispanic = (await adapter.read()).find((f) => f.key === "hispanic_ethnicity")!;
  assert.equal(await adapter.fill(hispanic, "No", null), true);
  const race = (await adapter.read()).find((f) => f.key === "race")!;
  assert.equal(race.label, "Please identify your race");
  assert.ok(race.options.includes("Asian"));
  // The profile's "South Asian | Asian": the first is not offered, the second is.
  assert.equal(await adapter.fill(race, "South Asian | Asian", null), true);
  assert.equal(adapter.current(race), "Asian");
  assert.deepEqual((race as { _trace?: string[] })._trace, ["options:6", "chose Asian"]);
  operation.finish();
  await window.happyDOM.close();
});

test("an answer no option names is reported unfilled, the menu closed", async () => {
  const { window, context, operation, doc } = stubhub();
  const adapter = greenhouse(context);
  operation.start();
  const gender = (await adapter.read()).find((f) => f.key === "gender")!;
  assert.equal(await adapter.fill(gender, "Nonbinary", null), false);
  assert.equal(adapter.current(gender), "");
  assert.equal(doc.getElementById("gender")!.getAttribute("aria-expanded"), "false");
  operation.finish();
  await window.happyDOM.close();
});

test("an answer is the option that begins with it as a word, not one that begins with its letters", async () => {
  const { window, context, operation, doc } = stubhub();
  doc.getElementById("eeo")!.append(select(doc, "school", "School", ["Mitchell College", "MIT (Massachusetts Institute of Technology)"]));
  const adapter = greenhouse(context);
  operation.start();
  const school = (await adapter.read()).find((f) => f.key === "school")!;
  assert.equal(await adapter.fill(school, "MIT", null), true);
  assert.equal(adapter.current(school), "MIT (Massachusetts Institute of Technology)");
  operation.finish();
  await window.happyDOM.close();
});
