import { test } from "node:test";
import assert from "node:assert/strict";
import { jsdomPage } from "./jsdom-page";
import { createTableAdapter } from "../adapters/table.js";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Dover (`jobs.dover.com/<company>/<id>`, where
// `app.dover.com/apply/...` redirects): first and last name, email, the
// resume, LinkedIn and phone, and the employer's questions, which Dover names
// by a uuid and labels with a styled div beside them: radio groups and text
// or long text. The resume's drop zone takes the file and removes its input,
// listing the file as "Resume: <name>" instead. The "Autofill from resume"
// drop zone above the form is Dover's own reader and is left alone.

// jobs.dover.com/hylight/f6affa49-7a16-4ce1-98c9-810996de63f9 as served on
// 2026-12-06: the form alone, scripts, styling and icons removed.
const HYLIGHT = "https://jobs.dover.com/hylight/f6affa49-7a16-4ce1-98c9-810996de63f9?src=app";

test("Dover's table reads its facts and the employer's radio and text questions", async () => {
  const page = jsdomPage(HYLIGHT, `<!doctype html><html><body>${fixture("dover-hylight.html")}</body></html>`);
  const adapter = createTableAdapter(table("dover"), page.context)!;
  assert.equal(adapter.ready(), true);
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["first_name", "last_name", "email", "resume", "linkedin", "phone"]);
  const source = byLabel(fields, "Please let us know how you first came to know about HyLight");
  assert.deepEqual([source.kind, source.required], ["select", true]);
  assert.ok(source.options.includes("Linkedin job search"));
  const why = byLabel(fields, "Can you tell us why you are applying?");
  assert.deepEqual([why.kind, why.required], ["long", true]);
  assert.equal(byLabel(fields, "Availability to start").required, false);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  assert.ok(await adapter.fill(source, "Linkedin job search", null));
  assert.equal(adapter.current(source), "Linkedin job search");
  assert.equal(adapter.submitButton!()?.textContent?.trim(), "Apply");
  page.close();
});

test("Dover's resume reads as attached once the drop zone lists it in place of its input", async () => {
  const page = jsdomPage(HYLIGHT, `<!doctype html><html><body>${fixture("dover-hylight.html")}</body></html>`);
  const adapter = createTableAdapter(table("dover"), page.context)!;
  const resume = (await adapter.read()).find(f => f.fact === "resume")!;
  const zone = page.document.querySelectorAll('input[type="file"]')[1]!.closest('[role="button"]')!;
  zone.outerHTML = "<div><div><div>Resume: <b>Casey_Morgan_Resume.pdf</b></div></div></div>";
  assert.equal(adapter.current(resume), "Casey_Morgan_Resume.pdf");
  page.close();
});
