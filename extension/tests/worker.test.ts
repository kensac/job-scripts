import { test } from "node:test";
import assert from "node:assert/strict";
import { STALE, storeLocal, toWorker } from "../runtime/worker";

function chromeWith(sendMessage: () => unknown, set: () => unknown = () => Promise.resolve()) {
  Object.defineProperty(globalThis, "chrome", { configurable: true, value: { runtime: { sendMessage }, storage: { local: { set } } } });
}

async function noUnhandledRejection(work: () => unknown): Promise<void> {
  const rejected: unknown[] = [];
  const listener = (reason: unknown) => rejected.push(reason);
  process.on("unhandledRejection", listener);
  try {
    await work();
    await new Promise(resolve => setTimeout(resolve, 0));
  } finally {
    process.off("unhandledRejection", listener);
  }
  assert.deepEqual(rejected, []);
}

test("a send the worker cannot take is stale, never an unhandled rejection", async () => {
  // Chrome rejects with "No SW" when the extension's worker is gone, throws
  // "Extension context invalidated" after a reload, and answers undefined
  // when nothing replied.
  for (const send of [() => Promise.reject(new Error("No SW")), () => { throw new Error("Extension context invalidated."); }, () => Promise.resolve(undefined)]) {
    chromeWith(send);
    await noUnhandledRejection(async () => assert.deepEqual(await toWorker({ kind: "policy" }), STALE));
  }
});

test("a worker's reply is passed through", async () => {
  chromeWith(() => Promise.resolve({ ok: true, json: { id: 1 } }));
  assert.deepEqual(await toWorker({ kind: "get", url: "https://example.com" }), { ok: true, json: { id: 1 } });
});

test("a storage write that fails leaves no unhandled rejection", async () => {
  chromeWith(() => Promise.resolve({}), () => Promise.reject(new Error("Extension context invalidated.")));
  await noUnhandledRejection(() => storeLocal({ theme: "dark" }));
});
