import { test } from "node:test";
import assert from "node:assert/strict";

import { chooseSide } from "../ui/placement.js";

const rect = (left: number, top: number, width: number, height: number) => ({ left, top, right: left + width, bottom: top + height });
const panel = { width: 400, height: 520, viewport: 1280 };

test("the panel stays right unless the left covers fewer of the page's actions", () => {
  assert.equal(chooseSide({ ...panel, actions: [] }), "right");
  assert.equal(chooseSide({ ...panel, actions: [rect(1050, 70, 160, 40)] }), "left");
  // Covered either way: the default corner holds.
  assert.equal(chooseSide({ ...panel, actions: [rect(100, 100, 40, 40), rect(1100, 100, 40, 40)] }), "right");
  // An action below the panel is not covered.
  assert.equal(chooseSide({ ...panel, actions: [rect(1100, 600, 100, 40)] }), "right");
});
