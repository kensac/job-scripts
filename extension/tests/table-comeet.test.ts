import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Comeet's application form is its own page
// (`www.comeet.co/jobs/<company>/<position>/apply?token=...`), opened in a
// frame by the posting's Apply on comeet.com and on an employer's careers
// page: the first and last name, email, phone, resume, LinkedIn and website
// where the form asks them, the GDPR and SMS consent boxes (ticked), the
// cover letter, portfolio, ID number and personal note as the form's own
// questions, and the employer's questionnaires (text, radio, checkbox and
// list answers). A list is a button that opens a menu of links, and reads
// "Choose" until something is picked: the table's picker names that
// placeholder by its words (`empty: {text}`), so it is never an answer.

const FRAME = "https://www.comeet.co/jobs/1A.007/D9.570/apply?token=";

test("Comeet's table reads its facts, its own questions and a questionnaire's radios", async () => {
  const page = jsdomPage(FRAME, fixture("comeet-vastdata.html"));
  const adapter = createTableAdapter(table("comeet"), page.context)!;
  assert.equal(adapter.host, "comeet");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact).sort(), ["email", "first_name", "last_name", "phone", "resume", "website"]);
  assert.deepEqual(fields.filter(f => !f.fact).map(f => `${f.label}: ${f.kind}${f.required ? " *" : ""}`), [
    "Cover Letter: file",
    "Portfolio: file",
    "Personal note: long",
    "Are you a US Citizen?: select *",
    "Do you hold dual citizenship anywhere: select",
    "Are you legally authorized to work in the United States?: select *",
    "Will you require any sponsorship in the future?: select *",
  ]);
  const sponsorship = byLabel(fields, "Will you require any sponsorship");
  assert.deepEqual(sponsorship.options, ["Yes", "No"]);
  page.operation.start();
  assert.equal(await adapter.fill(sponsorship, "No", null), true);
  page.operation.finish();
  assert.equal(adapter.current(sponsorship), "No");
  page.close();
});

test("a Comeet list reads Choose as no answer, and a pick as the answer", async () => {
  const page = jsdomPage(FRAME, fixture("comeet-ironscales.html"));
  const doc = page.document;
  // Comeet's menu sets the button's text to the option picked and closes;
  // a page with no layout shows a closed menu as gone.
  for (const option of doc.querySelectorAll("ul.dropdown-menu > li > a")) {
    option.addEventListener("click", () => {
      const toggle = option.closest(".dropdown")!.querySelector("a.dropdown-toggle")!;
      toggle.textContent = option.querySelector(".option-title")!.textContent + " ";
      option.closest("ul")!.remove();
    });
  }
  const adapter = createTableAdapter(table("comeet"), page.context)!;
  const fields = await adapter.read();
  const metro = byLabel(fields, "Are you located in the Atlanta or Boston Metro Area?");
  assert.deepEqual([metro.kind, metro.required], ["select", true]);
  assert.equal(adapter.current(metro), "");
  page.operation.start();
  assert.equal(await adapter.fill(metro, "No", null), true);
  page.operation.finish();
  assert.equal(adapter.current(metro), "No");
  page.close();
});
