import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import type { FormField } from "../adapters/types";
import { root, table, fixture } from "./table-helpers";

// What the table fills. SmartRecruiters (`jobs.smartrecruiters.com/oneclick-
// ui/company/<company>/publication/<id>`): the personal details, city and
// phone country pickers, resume, the experience and education editors, and the
// screening page's lists, yes or no choices, numbers, text and consents, all
// inside web components' shadow roots. On the posting page the panel offers
// the link to the form.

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

test("SmartRecruiters' posting offers its apply link and is not the form", () => {
  const page = jsdomPage("https://jobs.smartrecruiters.com/BoschGroup/744000165387458", '<!doctype html><html><body><a id="st-apply" href="https://jobs.smartrecruiters.com/oneclick-ui/company/BoschGroup/publication/c2f7e8a2">I\'m interested</a></body></html>');
  const adapter = createTableAdapter(table("smartrecruiters"), page.context)!;
  assert.equal(adapter.ready(), false);
  assert.equal(adapter.applyButton!()?.id, "st-apply");
  assert.equal(adapter.submitted(), false);
  page.close();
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
