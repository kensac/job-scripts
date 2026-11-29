import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { jsdomPage } from "./jsdom-page";
import { createRecipeAdapter } from "../adapters/recipe.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const workday = () => JSON.parse(readFileSync(path.join(root, "adapters/recipes/Workday.json"), "utf8"));
// The application questions page of a Workday posting as the extension
// captured it in a page report (fis.wd5.myworkdayjobs.com, 2026-09-08), with
// every answer reset to "Select One" so it carries the form and none of the
// person's choices. Each question is a <button aria-haspopup="listbox">
// whose value attribute is Workday's internal id for the chosen option.
const QUESTIONS = readFileSync(path.join(root, "tests/fixtures/workday-questionnaire.html"), "utf8");
const URL_ = "https://fis.wd5.myworkdayjobs.com/en-CA/searchjobs/job/US-FL-JAX-347/Forward-Deployed-Engineer_JR0300000/apply/applyManually";

function choose(document: Document, name: string, text: string, id: string) {
  const button = document.querySelector<HTMLButtonElement>(`button[name="${name}"]`)!;
  button.textContent = text;
  button.value = id;
  button.setAttribute("aria-label", ` ${text} Required`);
  (button.nextElementSibling as HTMLInputElement).value = id;
}

test("a Workday listbox question is a choice, and its answer is the option it shows", async () => {
  const page = jsdomPage(URL_, `<!doctype html><html><body><div data-automation-id="applyFlowPage">${QUESTIONS}</div></body></html>`);
  const adapter = createRecipeAdapter([workday()], page.context)!;
  const fields = await adapter.read();
  const sponsorship = fields.find(f => /require sponsorship/.test(f.label))!;
  assert.ok(sponsorship, fields.map(f => f.label).join(" / "));
  // Before: kind "text", so the model was asked for free text.
  assert.equal(sponsorship.kind, "select");
  // Unanswered reads as empty, not as the placeholder.
  assert.equal(adapter.current(sponsorship), "");
  choose(page.document, sponsorship.key, "No", "5135440702f10181037295e3ad014edf");
  // Before: the internal id, so a chosen "No" checked as a failed fill and
  // the panel listed the question as unanswered.
  assert.equal(adapter.current(sponsorship), "No");
  page.close();
});
