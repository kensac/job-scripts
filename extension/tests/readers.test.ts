import { test } from "node:test";
import assert from "node:assert/strict";
import { createReaderInjector } from "../background/readers.js";

test("a detected reader goes into the frame that found it, and only a known one", async () => {
  const injected: unknown[] = [];
  const inject = createReaderInjector(["avature", "eightfold"], { executeScript: async (call: unknown) => { injected.push(call); } });
  const sender = { tab: { id: 7 }, frameId: 3 };
  assert.deepEqual(await inject({ name: "avature" }, sender), { ok: true });
  assert.deepEqual(injected, [{ target: { tabId: 7, frameIds: [3] }, files: ["content-scripts/avature.js"] }]);
  assert.equal((await inject({ name: "../background" }, sender)).ok, false);
  assert.equal((await inject({ name: "workday" }, sender)).ok, false);
  assert.equal((await inject({ name: "avature" }, { frameId: 0 })).ok, false);
  assert.equal(injected.length, 1);
});
