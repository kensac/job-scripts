import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. BambooHR (`<company>.bamboohr.com/careers/<id>`): the
// form opens on the posting page from its Apply button. The personal details
// and address, the province and country lists, the resume (the page swaps its
// input for the file's name), pay, website, LinkedIn, school, the self-
// identification lists and veteran choice, and the employer's yes or no,
// choice, text and long-text questions. Its lists open from the keyboard only,
// so a list that does not open on a click is opened with Enter.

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
