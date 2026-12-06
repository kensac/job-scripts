import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Okta (`www.okta.com/company/careers/<team>/<title>-<id>/`,
// a server-rendered form on Okta's own site): first and last name, email,
// phone, the resume (sent with the form, not uploaded on its own), the
// LinkedIn and website boxes (found by their labels, as their ids are per
// posting), and the equal opportunity lists (veteran, race, gender). Every
// other row is a question by its own label: Okta's yes or no lists (work
// authorization, sponsorship, relationships, outside activities, past
// employment), their follow-up text boxes, and the two consent checkboxes,
// which a fill ticks. The resume and cover letter paste boxes and the cover
// letter are left alone.

const OKTA = "https://www.okta.com/company/careers/product/sr-director-product-marketing-auth0-8430605/";

test("Okta's table reads its facts, its questions and its consents", async () => {
  const page = jsdomPage(OKTA, fixture("okta-apply.html"));
  const adapter = createTableAdapter(table("okta"), page.context)!;
  assert.equal(adapter.host, "okta");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact),
    ["first_name", "last_name", "email", "phone", "resume", "linkedin", "website", "veteran", "ethnicity", "gender"]);
  assert.equal((fields.find(f => f.fact === "linkedin") as any)._el.name, "question_71222611");
  const sponsorship = byLabel(fields, "Will you now or in the future require Visa Sponsorship?");
  assert.deepEqual([sponsorship.kind, sponsorship.required, sponsorship.options], ["select", true, ["Yes", "No"]]);
  assert.equal(byLabel(fields, "If yes, please describe").kind, "text");
  const privacy = byLabel(fields, "I acknowledge and agree to the processing");
  assert.deepEqual([privacy.options, privacy.required], [["I acknowledge"], true]);
  assert.equal(byLabel(fields, "By checking this box, you consent").required, false);
  // The resume and cover letter's own controls are no questions.
  assert.equal(fields.filter(f => !f.fact && /resume|cover letter/i.test(f.label)).length, 0);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  page.operation.start();
  assert.equal(await adapter.fill(privacy, "I acknowledge", null), true);
  assert.equal(await adapter.fill(sponsorship, "No", null), true);
  page.operation.finish();
  assert.equal(adapter.current(privacy), "I acknowledge");
  assert.equal(adapter.current(sponsorship), "No");
  assert.equal(adapter.submitButton()?.id, "edit-submit-button");
  page.close();
});
