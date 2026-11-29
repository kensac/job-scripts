import { test } from "node:test";
import assert from "node:assert/strict";

import { INSET, MARGIN, clamp, fromAnchor, snap, toAnchor } from "../ui/mover.js";

const size = { w: 400, h: 500 };
const view = { w: 1280, h: 720 };

test("a position never leaves the window", () => {
  assert.deepEqual(clamp({ x: -300, y: 900 }, size, view), { x: MARGIN, y: view.h - size.h - MARGIN });
  assert.deepEqual(clamp({ x: 2000, y: -50 }, size, view), { x: view.w - size.w - MARGIN, y: MARGIN });
  // A panel taller than the window keeps its top on screen.
  assert.equal(clamp({ x: 10, y: 400 }, { w: 400, h: 900 }, view).y, MARGIN);
});

test("a drop near an edge snaps to it, and one in the open stays put", () => {
  assert.deepEqual(snap({ x: 20, y: 100 }, size, view), { x: INSET, y: 100 });
  assert.deepEqual(snap({ x: 500, y: 100 }, size, view), { x: 500, y: 100 });
  assert.deepEqual(snap({ x: 860, y: 200 }, size, view), { x: view.w - size.w - INSET, y: view.h - size.h - INSET });
});

test("a position is kept from its nearest corner and survives a resize there", () => {
  const anchor = toAnchor({ x: 860, y: 204 }, size, view);
  assert.deepEqual(anchor, { h: "right", v: "bottom", dx: 20, dy: 16 });
  const smaller = { w: 1000, h: 600 };
  assert.deepEqual(fromAnchor(anchor, size, smaller), { x: 580, y: 84 });
  assert.deepEqual(toAnchor({ x: 30, y: 40 }, size, view), { h: "left", v: "top", dx: 30, dy: 40 });
});
