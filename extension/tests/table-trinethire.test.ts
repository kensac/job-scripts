import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. TriNet Hire (`app.trinethire.com/companies/<id>/jobs/<id>`,
// the form on the posting page): first and last name, email, the address,
// city, state and postal code, phone, the resume (read back from the name the
// page shows once it took the file), LinkedIn, the salary (a box the page's
// script draws with "$ 0", or "$ 0.00" when the pay is per hour, which is no
// answer: the fact's `empty`), the latest school, and work authorization and
// sponsorship. Those two, like the other standard
// yes or no questions, are lists the page draws over a hidden select: the
// list's button is the control, and it shows its placeholder (marked
// `chosen-default`) until something is picked. Every other question is read by
// its own label: the other standard questions (lists and text, the hours of
// availability one box per day), the employer's questionnaire (radios and
// text) and the skills self-assessment (radios).

const MIGWAY = "https://app.trinethire.com/companies/632730-migway/jobs/109604-migway-is-hiring-otr-cdl-a-truck-drivers";
const ACLIVITI = "https://app.trinethire.com/companies/1126610-acliviti-consulting-group-llc/jobs/127080-ai-architect-remote-usa";

// The page's list script: a press on the button opens the list, drawn on
// opening, and a release on an option picks it into the hidden select.
function drawLists(doc: Document) {
  doc.addEventListener("mousedown", (event) => {
    const box = (event.target as Element).closest(".chosen-container");
    if (!box || box.classList.contains("chosen-with-drop")) return;
    const select = box.previousElementSibling as HTMLSelectElement;
    box.classList.add("chosen-with-drop");
    box.querySelector(".chosen-results")!.innerHTML = [...select.options].filter(o => o.value).map(o => `<li class="active-result" data-value="${o.value}">${o.text}</li>`).join("");
  });
  doc.addEventListener("mouseup", (event) => {
    const option = (event.target as Element).closest("li.active-result");
    if (!option) return;
    const box = option.closest(".chosen-container")!;
    (box.previousElementSibling as HTMLSelectElement).value = option.getAttribute("data-value")!;
    const button = box.querySelector("a.chosen-single")!;
    button.classList.remove("chosen-default");
    button.querySelector("span")!.textContent = option.textContent;
    box.classList.remove("chosen-with-drop");
    box.querySelector(".chosen-results")!.innerHTML = "";
  });
}

test("TriNet Hire's table reads its facts, its standard questions and the days of availability", async () => {
  const page = jsdomPage(MIGWAY, fixture("trinethire-migway.html"));
  const adapter = createTableAdapter(table("trinethire"), page.context)!;
  assert.equal(adapter.host, "trinethire");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact).sort(),
    ["address", "city", "email", "first_name", "last_name", "needs_sponsorship", "phone", "postal_code", "resume", "state", "work_authorized"]);
  for (const label of ["Are you 18 years of age or older?", "Do you have a Commercial Drivers License?"]) assert.equal(byLabel(fields, label).kind, "select", label);
  assert.deepEqual(fields.filter(f => /day$/.test(f.label)).map(f => f.label), ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]);
  assert.equal(byLabel(fields, "What languages do you speak?").kind, "text");
  // The hidden selects under the lists are not questions of their own.
  assert.equal(fields.filter(f => f.label === "Are you 18 years of age or older?").length, 1);
  // A list still on its placeholder holds no answer.
  assert.equal(adapter.current(fields.find(f => f.fact === "work_authorized")!), "");
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.close();
});

test("TriNet Hire's lists take a pick through the page's own list, and read back what they show", async () => {
  const page = jsdomPage(MIGWAY, fixture("trinethire-migway.html"));
  drawLists(page.document);
  const adapter = createTableAdapter(table("trinethire"), page.context)!;
  const fields = await adapter.read();
  const authorized = fields.find(f => f.fact === "work_authorized")!;
  const adult = byLabel(fields, "Are you 18 years of age or older?");
  page.operation.start();
  assert.equal(await adapter.fill(authorized, "Yes", null), true);
  assert.equal(await adapter.fill(adult, "Yes", null), true);
  page.operation.finish();
  assert.equal((page.document.getElementById("applicant_authorize_to_work_us") as HTMLSelectElement).value, "true");
  assert.equal((page.document.getElementById("applicant_over_18") as HTMLSelectElement).value, "true");
  assert.equal(adapter.current(authorized), "Yes");
  assert.equal(adapter.current(adult), "Yes");
  page.close();
});

test("TriNet Hire's questionnaire is read by its own labels, required where the page marks it", async () => {
  const page = jsdomPage(ACLIVITI, fixture("trinethire-acliviti.html"));
  const adapter = createTableAdapter(table("trinethire"), page.context)!;
  const fields = await adapter.read();
  const lead = byLabel(fields, "Have you served as the technical lead");
  assert.deepEqual([lead.kind, lead.required, lead.options], ["select", true, ["Yes", "No"]]);
  const describe = byLabel(fields, "Briefly describe a contact center solution");
  assert.deepEqual([describe.kind, describe.required], ["long", true]);
  page.operation.start();
  assert.equal(await adapter.fill(lead, "No", null), true);
  page.operation.finish();
  assert.equal(adapter.current(lead), "No");
  page.close();
});

test("TriNet Hire's salary box holds no answer on the page's \"$ 0\", and a real amount counts", async () => {
  const page = jsdomPage(ACLIVITI, fixture("trinethire-acliviti.html"));
  // The page's script draws the box over the "0.0" it is served with.
  const box = page.document.getElementById("applicant_desired_salary") as HTMLInputElement;
  box.value = "$ 0";
  const adapter = createTableAdapter(table("trinethire"), page.context)!;
  const salary = (await adapter.read()).find(f => f.fact === "desired_salary")!;
  assert.equal(adapter.current(salary), "");
  box.value = "$ 0.00";
  assert.equal(adapter.current(salary), "");
  page.operation.start();
  assert.equal(await adapter.fill(salary, "$ 120,000", null), true);
  page.operation.finish();
  assert.equal(adapter.current(salary), "$ 120,000");
  page.close();
});
