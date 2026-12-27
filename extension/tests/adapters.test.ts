import { test } from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";
import { Operation } from "../runtime/operation";
import { createAdapter as lever } from "../adapters/lever.js";
import { createAdapter as ashby } from "../adapters/ashby.js";
import { createAdapter as greenhouse } from "../adapters/greenhouse.js";
import { releaseAutomationFocus } from "../runtime/focus";
import { commitControl } from "../adapters/dom";
import type { Adapter, AdapterContext } from "../adapters/types";

function dom(markup: string, url = "https://jobs.lever.co/example/apply") {
  const window = new Window({ url });
  window.document.body.innerHTML = markup;
  for (const key of ["window", "document", "location", "Node", "HTMLElement", "HTMLInputElement", "HTMLTextAreaElement", "Event", "MouseEvent", "KeyboardEvent", "InputEvent", "FocusEvent", "CustomEvent", "CSS"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: key === "window" ? window : Reflect.get(window, key) });
  }
  const operation = new Operation(() => window.location.href, () => {});
  const context: AdapterContext = { operation, profile: {}, getPublicJson: async () => ({ ok: false }) };
  return { window, context, operation };
}

test("Lever reads and writes the same named facts without a window profile", async () => {
  const { window, context, operation } = dom('<form id="application-form"><div class="application-question"><label class="application-label">Email</label><input name="email"></div></form>');
  const adapter: Adapter = lever(context);
  const fields = await adapter.read();
  assert.equal(fields.length, 1);
  assert.equal(fields[0]!.fact, "email");
  operation.start();
  await adapter.fill(fields[0]!, "alex@example.com", null);
  assert.equal(adapter.current(fields[0]!), "alex@example.com");
  operation.finish();
  await window.happyDOM.close();
});

// The review applies an answer the form may already show: a choice that is
// already ticked is the answer taken, not a refusal.
for (const [name, create, markup, url] of [
  ["Lever", lever, '<form id="application-form"><div class="application-question"><div class="application-label">Languages</div><label><input type="checkbox" name="cards[a][field0]" value="Go">Go</label><label><input type="checkbox" name="cards[a][field0]" value="Rust">Rust</label></div></form>', "https://jobs.lever.co/example/apply"],
  ["Greenhouse", greenhouse, '<form id="application-form"><label for="q_go">Go</label><input type="checkbox" id="q_go" name="languages"><label for="q_rust">Rust</label><input type="checkbox" id="q_rust" name="languages"></form>', "https://job-boards.greenhouse.io/example/jobs/123"],
] as const) test(`${name} takes a choice that is already ticked`, async () => {
  const { window, context, operation } = dom(markup, url);
  const adapter: Adapter = create(context);
  const fields = await adapter.read();
  assert.equal(fields.length, 1);
  operation.start();
  assert.equal(await adapter.fill(fields[0]!, "Go", null), true);
  assert.equal(await adapter.fill(fields[0]!, "Go", null), true);
  assert.equal(adapter.current(fields[0]!), "Go");
  operation.finish();
  await window.happyDOM.close();
});

test("Ashby's canonical name field identifies the full-name fact despite its label", async () => {
  const { window, context } = dom('<div class="ashby-application-form-field-entry"><label for="_systemfield_name">Preferred First &amp; Last Name</label><input id="_systemfield_name"></div>', "https://jobs.ashbyhq.com/example/application");
  const fields = await ashby(context).read();
  assert.equal(fields.length, 1);
  assert.equal(fields[0]!.fact, "full_name");
  await window.happyDOM.close();
});

test("Ashby's location system field names the location fact whatever its question says", async () => {
  // The wrapper and input as served on jobs.ashbyhq.com on 2026-11-29: the
  // input has no id, so the field path is the only stable identity.
  const { window, context } = dom('<div class="_fieldEntry_1e3gg_28 ashby-application-form-field-entry" data-field-path="_systemfield_location"><label class="_heading_f7cvd_52 _required_f7cvd_91 _label_1e3gg_42 ashby-application-form-question-title" for="_systemfield_location">Where do you plan on working from (for payroll tax purposes)?</label><div class="_inputContainer_d7ago_28"><input class="_input_d7ago_28 ashby-application-form-input-autocomplete" placeholder="Start typing..." aria-autocomplete="list" aria-expanded="false" aria-haspopup="listbox" role="combobox" value=""><button class="_container_pjyt6_1 _toggleButton_d7ago_32"></button></div></div>', "https://jobs.ashbyhq.com/example/application");
  const fields = await ashby(context).read();
  assert.equal(fields.length, 1);
  assert.equal(fields[0]!.fact, "location");
  assert.equal(fields[0]!.kind, "select");
  await window.happyDOM.close();
});

test("Ashby's phone field is its tel input, not the texting consent radios nested under it", async () => {
  // Ramp's phone wrapper as reported on 2026-11-26, consent prose shortened.
  const radio = (name: string, value: string, text: string) => `<label class="_label_1rwuy_6"><input class="_radio_1rwuy_12" type="radio" name="${name}" value="${value}"><div class="_consentRadioLabel_q1pga_38"><div contenteditable="false" role="textbox" class="tiptap ProseMirror"><p>${text}</p></div></div></label>`;
  const { window, context } = dom(`<div class="_fieldEntry_1e3gg_28 ashby-application-form-field-entry" data-field-path="674bdb1c"><label class="_heading_f7cvd_52 _required_f7cvd_91 ashby-application-form-question-title" for="674bdb1c">Phone</label><input placeholder="1-415-555-1234..." name="674bdb1c" required="" id="674bdb1c" type="tel" class="ashby-application-form-input-text" value=""><div class="_phoneNumberConsentLegalText_q1pga_1 ashby-application-form-texting-consent-description"><div class="_consentBody_q1pga_8"><p>Check Yes or No to indicate your agreement to receive text message updates.</p></div><ul><li><p>SMS</p><div>${radio("smsConsent", "given", "<strong>Yes</strong> - I consent to receiving SMS text messages")}${radio("smsConsent", "notGiven", "<strong>No</strong> - I do not consent to receiving SMS text messages")}</div></li><li><p>WhatsApp</p><div>${radio("whatsAppConsent", "given", "<strong>Yes</strong> - I consent to receiving WhatsApp messages")}${radio("whatsAppConsent", "notGiven", "<strong>No</strong> - I do not consent to receiving WhatsApp messages")}</div></li></ul></div></div>`, "https://jobs.ashbyhq.com/example/application");
  const fields = await ashby(context).read();
  assert.deepEqual(fields.map(field => [field.key, field.label, field.kind, field.required]), [["674bdb1c", "Phone", "text", true]]);
  await window.happyDOM.close();
});

test("Ashby's education degree list takes any of the profile's spellings", async () => {
  const { window, context, operation } = dom('<div class="_repeatableEducationEntry_1"><label for="education_history-school">School</label><input id="education_history-school" role="combobox" value="State University"><label for="education_history-degree">Degree</label><select id="education_history-degree"><option value="">Select</option><option value="b">Bachelor of Science</option></select></div>', "https://jobs.ashbyhq.com/example/application");
  context.profile = { education: [{ school: "State University", degree: "BS | Bachelor of Science" }] };
  const adapter: Adapter = ashby(context);
  const education = (await adapter.read()).find(field => field.key === "education")!;
  operation.start();
  await adapter.fill(education, null, null);
  assert.equal(document.querySelector("select")!.value, "b");
  operation.finish();
  await window.happyDOM.close();
});

test("Ashby required radio questions inherit the question label's required marker", async () => {
  const { window, context } = dom('<fieldset class="ashby-application-form-field-entry"><label class="ashby-application-form-question-title _required_example_91">Work authorization</label><input type="radio" name="authorization" id="yes"><label for="yes">Yes</label><input type="radio" name="authorization" id="no"><label for="no">No</label></fieldset>', "https://jobs.ashbyhq.com/example/application");
  const fields = await ashby(context).read();
  assert.equal(fields.length, 1);
  assert.equal(fields[0]!.required, true);
  await window.happyDOM.close();
});

for (const [name, create, markup, url] of [
  ["Lever", lever, '<form id="application-form"><div class="application-question"><label class="application-label">Name</label><input name="name"></div></form>', "https://jobs.lever.co/example/apply"],
  ["Ashby", ashby, '<div class="ashby-application-form-field-entry"><label for="name">Name</label><input id="name"></div>', "https://jobs.ashbyhq.com/example/application"],
  ["Greenhouse", greenhouse, '<form id="application-form"><label for="name">Name</label><input id="name"></form>', "https://job-boards.greenhouse.io/example/jobs/123"],
] as const) test(`${name} cannot start writing while paused or after stop`, async () => {
  const { window, context, operation } = dom(markup, url);
  const adapter = create(context);
  const fields = await adapter.read();
  assert.equal(fields.length, 1);
  operation.start();
  operation.pause();
  const filling = adapter.fill(fields[0], "Do not write", null);
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(adapter.current(fields[0]), "");
  operation.stop();
  await assert.rejects(filling, { name: "AbortError" });
  assert.equal(adapter.current(fields[0]), "");
  operation.finish();
  await window.happyDOM.close();
});

test("automation releases its control focus and leaves the page scrollable", async () => {
  const { window } = dom('<input id="name">');
  const input = document.querySelector<HTMLInputElement>("input")!;
  await releaseAutomationFocus(document, async () => { input.focus(); });
  assert.notEqual(document.activeElement, input);
  await window.happyDOM.close();
});

test("stop cancels a pending field commit without emitting more form events", async () => {
  const { window, operation } = dom('<input id="name">');
  const input = document.querySelector<HTMLInputElement>("input")!;
  input.focus();
  let blurred = 0;
  input.addEventListener("blur", () => blurred++);
  operation.start();
  const committing = commitControl(input, operation);
  operation.stop();
  await assert.rejects(committing, { name: "AbortError" });
  assert.equal(blurred, 0);
  operation.finish();
  await window.happyDOM.close();
});

for (const focused of [false, true]) test(`field commit emits one blur and focusout pair (focused: ${focused})`, async () => {
  const { window, operation } = dom('<input id="name">');
  const input = document.querySelector<HTMLInputElement>("input")!;
  if (focused) input.focus();
  const seen: string[] = [];
  input.addEventListener("blur", () => seen.push("blur"));
  document.addEventListener("focusout", () => seen.push("focusout"));
  operation.start();
  await commitControl(input, operation);
  assert.deepEqual(seen, ["blur", "focusout"]);
  assert.notEqual(document.activeElement, input);
  operation.finish();
  await window.happyDOM.close();
});

// Markup from a production page report (Chime, 2026-10-03): once the resume
// uploads, Greenhouse replaces its file input with the file's name and a
// Remove button inside the same labelled group.
test("Greenhouse still reads an uploaded resume after the page drops its file input", async () => {
  const { window, context } = dom(
    '<form id="application-form">' +
      '<div role="group" aria-labelledby="upload-label-resume" class="file-upload"><div id="upload-label-resume" class="label upload-label">Resume/CV<span class="required">*</span></div>' +
      '<div class="file-upload__wrapper"><div class="file-upload__filename"><p class="body body__secondary">resume.pdf</p><button type="button" aria-label="Remove file"></button></div></div></div>' +
      '<div role="group" aria-labelledby="upload-label-cover_letter" class="file-upload"><div id="upload-label-cover_letter" class="label upload-label">Cover Letter</div>' +
      '<button type="button">Attach</button><label class="visually-hidden" for="cover_letter">Attach</label><input id="cover_letter" type="file"></div>' +
    "</form>",
    "https://job-boards.greenhouse.io/chime/jobs/8859182002",
  );
  context.getPublicJson = async () => ({ ok: true, json: { questions: [
    { label: "Resume/CV", required: true, fields: [{ name: "resume", type: "input_file" }, { name: "resume_text", type: "textarea" }] },
    { label: "Cover Letter", required: false, fields: [{ name: "cover_letter", type: "input_file" }, { name: "cover_letter_text", type: "textarea" }] },
  ] } });
  const adapter = greenhouse(context);
  const fields = await adapter.read();
  const resume = fields.find(f => f.key === "resume");
  assert.equal(resume?.kind, "file");
  assert.equal(adapter.current(resume!), "resume.pdf");
  // A file input that is still there and empty reads as empty.
  assert.equal(adapter.current(fields.find(f => f.key === "cover_letter")!), "");
  await window.happyDOM.close();
});

// Avante's confirmation page as captured in report 157 (2026-11-29), its
// links and logo trimmed. Its words match no generic thank-you phrase.
const AVANTE_CONFIRMATION = '<main class="main font-secondary"><div class="confirmation"><div class="image-container"><img alt="Avante Logo" class="logo"></div>' +
  '<div class="confirmation__content"><div><div class="body"><span><h1>Thanks for applying to Avante!</h1>' +
  "<p>Your application is in, and a real person on our team will read it. If it looks like a match, someone from our Talent Acquisition team will be in touch.</p></span></div>" +
  '<div class="confirmation__links"><a href="https://job-boards.greenhouse.io/avante" target="_top" class="btn btn--pill">View more jobs at Avante</a>' +
  '<a class="link" target="_top" href="https://job-boards.greenhouse.io/avante/jobs/4502314009">Back to job post</a></div></div></div></main>';

for (const url of [
  "https://job-boards.greenhouse.io/avante/jobs/4502314009/confirmation",
  "https://job-boards.greenhouse.io/embed/job_app/confirmation?for=avante&token=4502314009",
]) {
  test(`Greenhouse's confirmation page is a submitted application: ${new URL(url).pathname}`, async () => {
    const { window, context } = dom(AVANTE_CONFIRMATION, url);
    assert.equal(greenhouse(context).submitted(), true);
    await window.happyDOM.close();
  });
}

test("Greenhouse's application form is not a confirmation", async () => {
  const { window, context } = dom('<form id="application-form"><label for="first_name">First Name</label><input id="first_name"></form>', "https://job-boards.greenhouse.io/avante/jobs/4502314009");
  assert.equal(greenhouse(context).submitted(), false);
  await window.happyDOM.close();
});

test("Lever fills an employment card's end date when its labels are Start date and End date", async () => {
  const question = (label: string, n: number) => `<div class="application-question"><div class="application-label">${label}</div><input name="cards[e][field${n}]"></div>`;
  const { window, context, operation } = dom(`<form id="application-form"><div data-qa="additional-cards"><h4>Employment</h4>${question("Company", 0)}${question("Start date", 1)}${question("End date", 2)}${question("Recommended by", 3)}</div></form>`);
  context.profile = { experience: [{ company: "Acme", start: "2020-01", end: "2022-06" }] };
  const adapter: Adapter = lever(context);
  const fields = await adapter.read();
  assert.deepEqual(fields.map(field => field.key), ["experience"]);
  operation.start();
  assert.equal(await adapter.fill(fields[0]!, null, null), true);
  assert.deepEqual([...document.querySelectorAll("input")].map(input => input.value), ["Acme", "01/01/2020", "06/01/2022", ""]);
  operation.finish();
  await window.happyDOM.close();
});

test("Lever's cards take a profile date written with its month's name, and invent no month", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: new Date(2026, 8, 1) });
  const card = (kind: string, labels: string[]) => `<div data-qa="additional-cards"><h4>${kind}</h4>${labels.map(label => `<div class="application-question"><div class="application-label">${label}</div><input></div>`).join("")}</div>`;
  const education = card("Education", ["School", "Graduated?"]);
  const employment = card("Employment", ["Company", "Start date", "End date"]);
  const { window, context, operation } = dom(`<form id="application-form">${education.repeat(3)}${employment.repeat(2)}</form>`);
  context.profile = {
    education: [{ school: "A", end: "May 2026" }, { school: "B", end: "2026" }, { school: "C", end: "Fall 2026" }],
    experience: [{ company: "D", start: "June 2022", end: "Aug 2024" }, { company: "E", start: "2020", end: "01/2022" }],
  };
  const adapter: Adapter = lever(context);
  const fields = await adapter.read();
  operation.start();
  for (const field of fields) assert.equal(await adapter.fill(field, null, null), true);
  assert.deepEqual([...document.querySelectorAll("input")].map(input => input.value), ["A", "Yes", "B", "No", "C", "No", "D", "06/01/2022", "08/01/2024", "E", "2020", "01/01/2022"]);
  operation.finish();
  await window.happyDOM.close();
});
