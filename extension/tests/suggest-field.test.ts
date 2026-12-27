import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { suggestField } from "../runtime/page-fill.js";

// The bound the API declares, so the extension's copy cannot pass this while
// sending what the route refuses.
const schema = JSON.parse(readFileSync(join(import.meta.dirname, "..", "..", "openapi.json"), "utf8")).components.schemas.SuggestField;
const HINT_MAX: number = schema.properties.hint.anyOf.find((s: { maxLength?: number }) => s.maxLength).maxLength;

test("a hint longer than the suggest route accepts is cut to its bound", () => {
  // A saved answer the form's options did not hold comes back from resolve as
  // the hint, whole: here a list of skills kept from an earlier form.
  const saved = Array.from({ length: HINT_MAX }, (_, i) => `Skill ${i}`).join(" | ");
  const sent = suggestField({ key: "skills", label: "Skills", kind: "multiselect", options: ["Go"], hint: saved });
  assert.equal(sent.hint, saved.slice(0, HINT_MAX));
  assert.deepEqual(suggestField({ key: "city", label: "", kind: "text", options: [], hint: null }),
    { key: "city", label: "city", kind: "text", options: [], hint: undefined });
});
