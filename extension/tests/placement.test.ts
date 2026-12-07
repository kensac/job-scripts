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

test("a corner held is kept unless the other covers fewer actions", () => {
  const under = (left: number) => [rect(left, 100, 40, 40)];
  // Nothing under either: the left corner it holds stays, no return trip.
  assert.equal(chooseSide({ ...panel, actions: [], current: "left" }), "left");
  // Covered either way: it stays.
  assert.equal(chooseSide({ ...panel, actions: [...under(100), ...under(1100)], current: "left" }), "left");
  // Covered where it is and clear across: it moves.
  assert.equal(chooseSide({ ...panel, actions: under(100), current: "left" }), "right");
  assert.equal(chooseSide({ ...panel, actions: under(1100), current: "right" }), "left");
});
