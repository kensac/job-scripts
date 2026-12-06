import { test } from "node:test";
import assert from "node:assert/strict";
import { jsdomPage } from "./jsdom-page";
import { createTableAdapter } from "../adapters/table.js";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. JobScore (careers.jobscore.com): the posting offers
// "Apply for this job" (`/apply_flow/applications/go?job_id=`), which leads to
// one page holding the contact details, the online profile links, the source
// list and the employer's questions. The resume is a page of its own,
// reached from that page's Add Resume link: its drop zone takes the file,
// uploads it and lists it, and Continue goes back. An employer that asks for
// an agreement first (`/apply_flow/application_agreements/`) shows only an
// Agree button there, which is the person's to press, so that page is skipped.
// Employment and education sit in sections that open on their own edit link
// and are saved by the section, so the table leaves them to the person.

// careers.jobscore.com/apply_flow/standard_applications/apply?job_id=c70mCs9Xfa35dJ1shHKyMm
// (Finalsite, Project Manager) and its resume page as served on 2026-12-06.
const FORM = "https://careers.jobscore.com/apply_flow/standard_applications/apply?job_id=c70mCs9Xfa35dJ1shHKyMm";
const RESUME = "https://careers.jobscore.com/apply_flow/resume_import/new?from=unregistered_apply&job_id=c70mCs9Xfa35dJ1shHKyMm";

test("JobScore's table reads the contact facts, the source list and the employer's questions", async () => {
  const page = jsdomPage(FORM, `<!doctype html><html><body>${fixture("jobscore-finalsite.html")}</body></html>`);
  const adapter = createTableAdapter(table("jobscore"), page.context)!;
  assert.equal(adapter.ready(), true);
  const fields = await adapter.read();
  // State is a list for the United States and a box for anywhere else; the
  // page shows one of them, and jsdom, which lays nothing out, shows both.
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["first_name", "middle_name", "last_name", "email", "phone", "address", "address_2", "city", "state", "state", "postal_code", "country", "website", "linkedin"]);
  const source = byLabel(fields, "How did you first hear about us?");
  assert.deepEqual([source.kind, source.required], ["select", true]);
  assert.ok(source.options.includes("Social Network"));
  assert.equal(byLabel(fields, "Work Authorization").required, true);
  const employee = byLabel(fields, "Are you a current employee of Finalsite?");
  assert.deepEqual([employee.kind, employee.required, employee.options.length], ["multiselect", true, 4]);
  assert.equal(byLabel(fields, "If offered the position, when are you available to start?").kind, "text");
  assert.equal(byLabel(fields, "What is your desired annual base compensation?").required, true);
  // The source's follow-up lists, read when the page shows them.
  assert.equal(byLabel(fields, "Which Job Board?").kind, "select");
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  const country = fields.find(f => f.fact === "country")!;
  assert.ok(await adapter.fill(country, "United States", null));
  assert.equal(adapter.current(country), "United States");
  assert.equal(adapter.submitButton!()?.id, "apply-button");
  page.close();
});

test("JobScore's resume page takes the resume, reads it from the list of files, and continues with Continue", async () => {
  const page = jsdomPage(RESUME, `<!doctype html><html><body>${fixture("jobscore-resume.html")}</body></html>`);
  const adapter = createTableAdapter(table("jobscore"), page.context)!;
  const fields = await adapter.read();
  assert.deepEqual(fields.map(f => f.fact), ["resume"]);
  page.document.querySelector("#resume_doc .files-list")!.textContent = "Casey_Morgan_Resume.pdf";
  assert.equal(adapter.current(fields[0]!), "Casey_Morgan_Resume.pdf");
  assert.equal(adapter.nextButton!()?.id, "next");
  page.close();
});

test("JobScore's posting offers its application link, and its agreement page is not read", () => {
  const posting = jsdomPage("https://careers.jobscore.com/careers/finalsite/jobs/project-manager-c70mCs9Xfa35dJ1shHKyMm", '<!doctype html><html><body><a class="js-btn js-btn-block js-btn-apply" name="apply-now" href="/apply_flow/applications/go?job_id=c70mCs9Xfa35dJ1shHKyMm">Apply for this job</a></body></html>');
  const adapter = createTableAdapter(table("jobscore"), posting.context)!;
  assert.equal(adapter.ready(), false);
  assert.equal(adapter.applyButton!()?.getAttribute("name"), "apply-now");
  posting.close();
  const agreement = jsdomPage("https://careers.jobscore.com/apply_flow/application_agreements/new?job_id=dJ7JaKHXHmWyBv0j1OhRLz", "<!doctype html><html><body><form><button type=\"submit\" name=\"submit\" value=\"agree\">Agree</button></form></body></html>");
  assert.equal(createTableAdapter(table("jobscore"), agreement.context), undefined);
  agreement.close();
});
