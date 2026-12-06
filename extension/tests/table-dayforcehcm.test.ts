import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table } from "./table-helpers";

// What the table fills. Dayforce
// (`jobs.dayforcehcm.com/<locale>/<company>/<portal>/jobs/<id>/apply/...`,
// applying without an account): the resume, which Dayforce reads into the form
// (the fill waits for it, keeps what it read and fills the rest), the personal
// details, the country, state, dialing code and source lists, the other
// personal questions (the preferred contact method, the source's details), the
// education and employment records, one profile row per record, and the
// questionnaire's choices, lists and text. A record Dayforce opened from the
// resume that it will not save (it may ask why a role ended) is left open for
// you. On the posting page the panel offers the Apply button.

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
