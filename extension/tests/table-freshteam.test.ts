import { test } from "node:test";
import assert from "node:assert/strict";
import { jsdomPage } from "./jsdom-page";
import { createTableAdapter } from "../adapters/table.js";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Freshteam (`<company>.freshteam.com/jobs/<id>/<title>`):
// the form sits hidden on the posting page until its Apply Now link
// (`#applicant-form`) shows it, which the table's `open` presses. Then the
// resume (its "Apply With Resume" button names the file it took), first,
// middle and last name, email, mobile and phone, the first web link, and the
// consent box an employer adds (ticked). Every other row is the employer's
// own field, a list, text box or textarea under its own label or a box to
// tick, read as a question and required when its label carries Freshteam's
// `.required` mark. A submitted form shows `#applicant-success`.

// haptik.freshteam.com/jobs/oT8q_OZbG3MY/implementation-analyst as served on
// 2026-12-06: the application block alone, scripts and the captcha removed.
const HAPTIK = "https://haptik.freshteam.com/jobs/oT8q_OZbG3MY/implementation-analyst";
const haptik = () => jsdomPage(HAPTIK, `<!doctype html><html><body><a href="#applicant-form" class="btn btn-custom">Apply Now</a>${fixture("freshteam-haptik.html")}</body></html>`);

test("Freshteam's table reads its facts and the employer's own fields", async () => {
  const page = haptik();
  const adapter = createTableAdapter(table("freshteam"), page.context)!;
  assert.equal(adapter.ready(), true);
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["resume", "first_name", "middle_name", "last_name", "email", "phone", "consent"]);
  const notice = byLabel(fields, "Notice Period");
  assert.deepEqual([notice.kind, notice.required], ["select", true]);
  assert.equal(byLabel(fields, "Expected CTC").kind, "text");
  assert.equal(byLabel(fields, "Gender").kind, "select");
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  const consent = fields.find(f => f.fact === "consent")!;
  assert.ok(await adapter.fill(consent, "yes", null));
  assert.equal(adapter.current(consent), "Yes");
  assert.equal(adapter.submitted(), false);
  page.document.getElementById("applicant-success")!.classList.remove("hide");
  assert.equal(adapter.submitted(), true);
  page.close();
});
