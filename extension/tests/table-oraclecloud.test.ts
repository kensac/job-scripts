import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture } from "./table-helpers";

// What the table fills. Oracle Cloud's candidate experience
// (`<host>/hcmUI/CandidateExperience/<lang>/sites/<site>/job/<id>/apply/email`)
// opens its apply flow on a page that asks for the email and a required
// "I agree with the terms and conditions" box, the page's legal disclaimer:
// a hidden checkbox under `legal-disclaimer` that the page draws its own box
// over. The box is the consent fact, ticked, and never one of the ethnicity
// choices, which the page draws the same way. The rest of the table is a
// baseline from the earlier extension tables (see the extension's README).

const EMAIL = "https://eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_45001/job/333288/apply/email";

test("Oracle Cloud's table ticks the legal disclaimer on the email page", async () => {
  const page = jsdomPage(EMAIL, fixture("oraclecloud-email.html"));
  const adapter = createTableAdapter(table("oraclecloud"), page.context)!;
  const fields = await adapter.read();
  // The disclaimer is drawn like the ethnicity boxes, and is not one.
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["email", "consent"]);
  const consent = fields.find(f => f.fact === "consent")!;
  assert.equal(consent.required, true);
  assert.equal(adapter.current(consent), "");
  page.operation.start();
  assert.equal(await adapter.fill(consent, "Yes", null), true);
  page.operation.finish();
  assert.equal((page.document.getElementById("legal-disclaimer-checkbox") as HTMLInputElement).checked, true);
  assert.equal(adapter.current(consent), "Yes");
  page.close();
});
