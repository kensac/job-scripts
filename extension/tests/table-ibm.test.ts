import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table } from "./table-helpers";

// What the table fills. IBM's careers site (`careers.ibm.com/job/<id>`, and
// `careers.ibm.com/<locale>/careers/JobDetail?jobId=<id>`, where the posting
// redirects): first and last name, email, the resume and country. The form
// asks no questions of its own that the earlier table read.
//
// This table is a converted baseline, not yet checked against a live form:
// IBM's apply goes through an IBMid sign-in at login.ibm.com, so the form
// sits behind an account. It was carried over once from the earlier
// extension table, as the other sign-in-gated systems were. The earlier
// table named the "Upload resume" label itself as the resume's control,
// which takes no file; this one names the file input inside or right after
// that label. The markup below is written from the table's own selectors;
// the first fill of a live form will fix the table.

const POSTING = "https://careers.ibm.com/en_US/careers/JobDetail?jobId=126899";

const FORM = `<form>
  <input name="firstName"><input name="lastName"><input name="uname">
  <label>Upload resume<input type="file" name="resume"></label>
  <select name="country"><option value="">Select</option><option value="US">United States</option><option value="CA">Canada</option></select>
  <button type="submit" class="saveButton">Submit</button>
</form>`;

test("IBM's table reads its facts", async () => {
  const page = jsdomPage(POSTING, FORM);
  const adapter = createTableAdapter(table("ibm"), page.context)!;
  assert.equal(adapter.host, "ibm");
  const fields = await adapter.read();
  assert.deepEqual(fields.map(f => f.fact), ["first_name", "last_name", "email", "resume", "country"]);
  page.operation.start();
  assert.equal(await adapter.fill(fields.find(f => f.fact === "country")!, "United States", null), true);
  page.operation.finish();
  assert.equal(adapter.current(fields.find(f => f.fact === "country")!), "United States");
  assert.equal(adapter.submitButton()?.textContent, "Submit");
  assert.equal(adapter.submitted(), false);
  page.close();
});
