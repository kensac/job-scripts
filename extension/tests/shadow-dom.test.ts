import { test } from "node:test";
import assert from "node:assert/strict";
import { jsdomPage } from "./jsdom-page";
import { createRecipeSelectors } from "../adapters/recipe-selectors.js";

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
