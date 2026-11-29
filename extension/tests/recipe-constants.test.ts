import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// A recipe variant's `value` replaces the person's answer with a constant.
// The bundled tables came from another product and carried its own name as
// the person's referral source ("Simplify.jobs" on Dayforce, Paylocity and
// Taleo) and a made-up salary (100000 on Workable).
const root = fileURLToPath(new URL("../", import.meta.url));
const recipes = readdirSync(path.join(root, "adapters/recipes")).filter(file => file.endsWith(".json"))
  .map(file => ({ file, recipe: JSON.parse(readFileSync(path.join(root, "adapters/recipes", file), "utf8")) }));

// Facts whose constant is the form's spelling of the profile's own default:
// ADP's phone type select takes the option code of "Mobile".
const FORM_CODES = new Set(["phone_type"]);

function* strings(node: unknown, at: string): Generator<[string, string]> {
  if (typeof node === "string") yield [at, node];
  else if (Array.isArray(node)) for (const [i, item] of node.entries()) yield* strings(item, `${at}[${i}]`);
  else if (node && typeof node === "object") for (const [key, item] of Object.entries(node)) yield* strings(item, `${at}.${key}`);
}

test("no recipe names another product as the person's answer", () => {
  const found = recipes.flatMap(({ file, recipe }) => [...strings(recipe.fields, file)].filter(([, s]) => /simplify/i.test(s)).map(([at]) => at));
  assert.deepEqual(found, []);
});

test("a field the profile answers is filled with the person's answer, not a constant", () => {
  const found: string[] = [];
  for (const { file, recipe } of recipes) {
    for (const field of recipe.fields || []) {
      if (!field.fact || FORM_CODES.has(field.fact)) continue;
      for (const variant of field.variants || []) {
        if (typeof variant.value === "string") found.push(`${file} ${field.name}: ${JSON.stringify(variant.value)}`);
      }
    }
  }
  assert.deepEqual(found, []);
});
