import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { jsdomPage } from "./jsdom-page";
import { createRecipeAdapter } from "../adapters/recipe.js";
import { createRecipeSelectors } from "../adapters/recipe-selectors.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const recipe = (name: string) => JSON.parse(readFileSync(path.join(root, "adapters/recipes", name), "utf8"));
const fixture = (name: string) => readFileSync(path.join(root, "tests/fixtures", name), "utf8");
const ONECLICK = "https://jobs.smartrecruiters.com/oneclick-ui/company/Intelerad/publication/7131bdd4-3002-4bf5-a587-2ef4d4b1b409?dcr_ci=Intelerad";

// The personal-information section of SmartRecruiters' oneclick-ui form as
// served on 2026-11-29: spl-input web components whose <input> sits in their
// open shadow root, beside a nested spl-internal-form-field shadow root.
test("SmartRecruiters' recipe reads and fills the inputs inside spl-input's shadow root", async () => {
  const page = jsdomPage(ONECLICK, `<!doctype html><html><body><form>${fixture("smartrecruiters-oneclick-personal.html")}</form></body></html>`);
  const adapter = createRecipeAdapter([recipe("SmartRecruiters.json")], page.context)!;
  const fields = await adapter.read();
  const facts = fields.map(f => f.key);
  for (const key of ["fact:first_name", "fact:last_name", "fact:email", "fact:email_confirm"]) assert.ok(facts.includes(key), `${key} in ${facts.join(", ")}`);
  const first = fields.find(f => f.key === "fact:first_name")!;
  page.operation.start();
  await adapter.fill(first, "Alex", null);
  page.operation.finish();
  assert.equal(adapter.current(first), "Alex");
  const input = page.document.querySelector("spl-input#first-name-input")!.shadowRoot!.querySelector("input")!;
  assert.equal(input.value, "Alex");
  page.close();
});

test("a path crosses nested shadow roots and a root's own top-level element", () => {
  const page = jsdomPage("https://example.com/", "<!doctype html><html><body><x-outer></x-outer><x-radio value=\"Yes\"></x-radio></body></html>");
  const outer = page.document.querySelector("x-outer")!.attachShadow({ mode: "open" });
  outer.innerHTML = "<div><x-inner></x-inner></div>";
  const inner = outer.querySelector("x-inner")!.attachShadow({ mode: "open" });
  inner.innerHTML = '<label>Name</label><input id="deep">';
  page.document.querySelector("x-radio")!.attachShadow({ mode: "open" }).innerHTML = '<sdf-radio-button checked=""></sdf-radio-button><span></span>';
  const { $x, anyGroup } = createRecipeSelectors(page.operation);
  assert.deepEqual($x(".//x-outer/shadow-root//x-inner/shadow-root//input").map(n => (n as Element).id), ["deep"]);
  assert.deepEqual($x('.//x-outer/shadow-root//x-inner/shadow-root/label[.="Name"]/following-sibling::input').map(n => (n as Element).id), ["deep"]);
  assert.equal($x('.//x-radio[@value="Yes"]/shadow-root/self::sdf-radio-button').length, 1);
  assert.equal($x('.//x-radio[@value="Yes"]/shadow-root/self::span').length, 1);
  assert.equal($x(".//x-outer/shadow-root//input").length, 0, "a part stays inside its own shadow root");
  assert.equal($x(".//missing/shadow-root//input").length, 0);
  assert.equal(anyGroup([[".//x-outer/shadow-root//x-inner"]]), true);
  page.close();
});
