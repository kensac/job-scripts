import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { CHECK_PAGE, RELOAD_KEY, checkWorker, recoverWorker, resumeAfterReload, workerIsCurrent } from "../runtime/worker-build";

const BUILD = "0.5.0 · abc12345 · built 2026-12-05 · 1";
// What a worker from before the build route answers: it took the message for
// an API call without a path (the OptiPlex Chrome, 2026-12-05).
const OLD_WORKER = { ok: false, status: 404, json: { detail: "Not Found" } };

function memoryStorage(initial: Record<string, unknown> = {}) {
  const data: Record<string, unknown> = { ...initial };
  return {
    data,
    get: async (key: string) => (key in data ? { [key]: data[key] } : {}),
    set: async (items: Record<string, unknown>) => { Object.assign(data, items); },
  } as unknown as chrome.storage.StorageArea & { data: Record<string, unknown> };
}

test("only a worker answering with this build's id is current", async () => {
  assert.equal(await workerIsCurrent(async () => ({ ok: true, build: BUILD }), BUILD), true);
  assert.equal(await workerIsCurrent(async () => ({ ok: true, build: "0.5.0 · other" }), BUILD), false);
  assert.equal(await workerIsCurrent(async () => OLD_WORKER, BUILD), false);
  assert.equal(await workerIsCurrent(async () => { throw new Error("No SW"); }, BUILD), false);
});

test("a content script loads the check page only when the worker is another build's", async () => {
  const { window } = new JSDOM("<!doctype html><body></body>");
  const doc = window.document;
  const pageUrl = (path: string) => `chrome-extension://id/${path}`;
  const resume = "https://careers.mantech.com/en_US/careers/JobDetail/63789";

  assert.equal(await checkWorker(async () => ({ ok: true, build: BUILD }), { resume, doc, pageUrl, build: BUILD }), false);
  assert.equal(doc.querySelectorAll("iframe").length, 0);

  // This content script's own extension was reloaded under the page.
  assert.equal(await checkWorker(async () => ({ ok: false, stale: true, status: 0 }), { resume, doc, pageUrl, build: BUILD }), false);
  assert.equal(doc.querySelectorAll("iframe").length, 0);

  assert.equal(await checkWorker(async () => OLD_WORKER, { resume, doc, pageUrl, build: BUILD }), true);
  const frame = doc.querySelector("iframe");
  assert.ok(frame);
  assert.equal(frame.src, `chrome-extension://id/${CHECK_PAGE}?resume=${encodeURIComponent(resume)}`);
  assert.equal(frame.style.display, "none");
});

test("an old worker reloads the extension once per build, never in a loop", async () => {
  const storage = memoryStorage();
  let reloads = 0;
  const deps = { send: async () => OLD_WORKER, storage, reload: () => { reloads += 1; }, resume: "https://jobs.example.com/careers/job/1", build: BUILD, now: () => 1000 };

  assert.equal(await recoverWorker(deps), "reloading");
  assert.equal(reloads, 1);
  assert.deepEqual(storage.data[RELOAD_KEY], { build: BUILD, at: 1000, resume: "https://jobs.example.com/careers/job/1" });

  // The reload did not take (Chrome kept the old worker): no second reload.
  assert.equal(await recoverWorker(deps), "tried");
  assert.equal(reloads, 1);

  // A later build gets its own one reload.
  assert.equal(await recoverWorker({ ...deps, build: "0.5.1 · next" }), "reloading");
  assert.equal(reloads, 2);
});

test("a current worker is left alone", async () => {
  const storage = memoryStorage();
  let reloads = 0;
  assert.equal(await recoverWorker({ send: async () => ({ ok: true, build: BUILD }), storage, reload: () => { reloads += 1; }, resume: null, build: BUILD }), "current");
  assert.equal(reloads, 0);
  assert.deepEqual(storage.data, {});
});

test("a resume page that is not https is not recorded", async () => {
  const storage = memoryStorage();
  await recoverWorker({ send: async () => OLD_WORKER, storage, reload: () => {}, resume: "javascript:alert(1)", build: BUILD, now: () => 5 });
  assert.equal((storage.data[RELOAD_KEY] as { resume: unknown }).resume, null);
});

test("the worker after the reload gives the asking page its detector back, once", async () => {
  const resume = "https://jobs.northropgrumman.com/careers/job/1340075715304";
  const storage = memoryStorage({ [RELOAD_KEY]: { build: BUILD, at: 1000, resume } });
  const injected: number[] = [];
  const deps = {
    storage,
    findTabs: async (url: string) => (url === resume ? [7, 9] : []),
    inject: async (tabId: number) => { injected.push(tabId); },
    build: BUILD,
    now: () => 2000,
  };
  assert.deepEqual(await resumeAfterReload(deps), [7, 9]);
  assert.deepEqual(injected, [7, 9]);
  // The guard stays; the page is consumed.
  assert.deepEqual(storage.data[RELOAD_KEY], { build: BUILD, at: 1000, resume: null });
  assert.deepEqual(await resumeAfterReload(deps), []);
  assert.deepEqual(injected, [7, 9]);
});

test("a stale or foreign resume record injects nothing", async () => {
  const resume = "https://jobs.example.com/careers/job/1";
  for (const recorded of [{ build: "other", at: 1000, resume }, { build: BUILD, at: 1000 - 120_000, resume }]) {
    const injected: number[] = [];
    const storage = memoryStorage({ [RELOAD_KEY]: recorded });
    await resumeAfterReload({ storage, findTabs: async () => [3], inject: async (id) => { injected.push(id); }, build: BUILD, now: () => 1000 });
    assert.deepEqual(injected, []);
  }
});
