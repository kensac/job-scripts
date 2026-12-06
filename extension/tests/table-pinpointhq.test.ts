import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Pinpoint (`<company>.pinpointhq.com/<lang>/postings/<id>/applications/new`,
// one page): first, last and preferred name, email, phone, LinkedIn, the
// resume, the address block some companies ask for (country and state are
// lists picked from, street, city and zip are text), and the processing
// consent, which a fill ticks. Every other row is a question by its own
// label: the company's yes or no questions (drawn as two radios), text,
// number and list questions, and the equal opportunity lists. The
// "Other job preferences" lists (a second and third role) are left alone.

const ASTROLAB = "https://astrolab.pinpointhq.com/en/postings/608c888c-4336-48d5-9287-2998265b008b/applications/new";
const CONFLUENCE = "https://confluence.pinpointhq.com/en/postings/89b20a5d-362a-4c2c-a074-98475750c645/applications/new";

test("Pinpoint's table reads the contact rows, the questions and the consent", async () => {
  const page = jsdomPage(ASTROLAB, fixture("pinpointhq-astrolab.html"));
  const adapter = createTableAdapter(table("pinpointhq"), page.context)!;
  assert.equal(adapter.host, "pinpointhq");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact),
    ["first_name", "last_name", "email", "phone", "linkedin", "resume", "consent"]);
  const authorized = byLabel(fields, "Are you legally authorized to work in the United States of America?");
  assert.deepEqual([authorized.kind, authorized.required, authorized.options], ["select", true, ["Yes", "No"]]);
  assert.equal(byLabel(fields, "What are your compensation expectations?").required, false);
  assert.equal(byLabel(fields, "How did you hear about this job?").required, true);
  const gender = byLabel(fields, "Gender");
  assert.deepEqual([gender.kind, gender.required], ["select", false]);
  // Another role's lists are no question of this application.
  assert.equal(fields.filter(f => /^(Locations|Job Title)$/.test(f.label)).length, 0);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.operation.start();
  assert.equal(await adapter.fill(authorized, "Yes", null), true);
  page.operation.finish();
  assert.equal(adapter.current(authorized), "Yes");
  // A list nothing was picked from shows its placeholder: no answer.
  assert.equal(adapter.current(gender), "");
  assert.match(adapter.submitButton()?.textContent || "", /Submit Application/);
  page.close();
});

test("Pinpoint's table reads the address block a company adds", async () => {
  const page = jsdomPage(CONFLUENCE, fixture("pinpointhq-confluence.html"));
  const adapter = createTableAdapter(table("pinpointhq"), page.context)!;
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact),
    ["first_name", "preferred_name", "last_name", "email", "phone", "linkedin", "country", "address", "city", "postal_code", "resume", "consent"]);
  const state = byLabel(fields, "State");
  assert.deepEqual([state.kind, state.required], ["select", true]);
  assert.equal(byLabel(fields, "What are your base salary expectations").kind, "text");
  assert.equal(byLabel(fields, "If in the US are you a US citizen or Green Card holder").required, true);
  page.close();
});

// The equal opportunity lists as react-select draws each once opened
// (tests/fixtures/pinpointhq-astrolab-lists.html), on the Astrolab form's
// own controls: the menu opens on a press of the control, a pick shows the
// option in place of the placeholder and closes it, Escape closes it.
function opportunityLists(doc: Document) {
  for (const [, label, menu] of fixture("pinpointhq-astrolab-lists.html").matchAll(/<!-- (.+?) -->\n(<div.*)/g)) {
    const container = doc.getElementById(`application_form_equality_monitoring_${label}`)!;
    const control = container.querySelector(".react-select__control")!;
    control.addEventListener("mousedown", () => { if (!container.querySelector(".react-select__menu")) control.insertAdjacentHTML("afterend", menu!); });
    control.addEventListener("keydown", (e) => { if ((e as KeyboardEvent).key === "Escape") container.querySelector(".react-select__menu")?.remove(); });
    container.addEventListener("click", (e) => {
      const option = (e.target as Element).closest(".react-select__option");
      if (!option) return;
      container.querySelector(".react-select__placeholder")!.outerHTML = `<div class="react-select__single-value">${option.textContent}</div>`;
      container.querySelector(".react-select__menu")!.remove();
    });
  }
}

test("Pinpoint's equal opportunity lists take a declined answer from the options they draw", async () => {
  const page = jsdomPage(ASTROLAB, fixture("pinpointhq-astrolab.html"));
  opportunityLists(page.document);
  const adapter = createTableAdapter(table("pinpointhq"), page.context)!;
  const fields = await adapter.read();
  const lists = ["Gender", "Ethnicity/Race", "Voluntary Self-Identification of Disability"].map(l => byLabel(fields, l));
  assert.deepEqual(lists.map(f => f.options), [[], [], []], "the lists show no options until opened");
  page.operation.start();
  for (const f of lists) assert.equal(await adapter.fill(f, "Decline to self-identify", null), true, f.label);
  page.operation.finish();
  assert.deepEqual(lists.map(f => adapter.current(f)), ["Do Not Wish to Disclose", "Do Not Wish to Disclose", "I do not want to answer"]);
  page.close();
});

test("A Pinpoint list that names nothing the value is is closed and left for the model", async () => {
  const page = jsdomPage(ASTROLAB, fixture("pinpointhq-astrolab.html"));
  opportunityLists(page.document);
  const adapter = createTableAdapter(table("pinpointhq"), page.context)!;
  const gender = byLabel(await adapter.read(), "Gender");
  page.operation.start();
  assert.equal(await adapter.fill(gender, "Purple", null), false);
  page.operation.finish();
  assert.equal(adapter.current(gender), "");
  assert.deepEqual((gender as { _seen?: string[] })._seen, ["Male", "Female", "Non-Binary", "Do Not Wish to Disclose"]);
  assert.equal(page.document.querySelectorAll(".react-select__menu").length, 0, "the list was left open");
  page.close();
});
