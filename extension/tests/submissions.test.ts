import { test } from "node:test";
import assert from "node:assert/strict";

import { SubmissionStore } from "../background/submissions.js";

function memory() {
  const values = new Map<string, unknown>();
  return {
    async get(key: string) { return { [key]: values.get(key) }; },
    async set(entries: Record<string, unknown>) { for (const [k, v] of Object.entries(entries)) values.set(k, v); },
    async remove(key: string) { values.delete(key); },
  };
}

// Google's apply/<uuid> names no posting; the results page it was opened from
// does. A submit made without Autofill opens its fill in the worker, and
// without the opener the API recorded it against no posting and no company.
test("a submit made without Autofill sends the page the form was opened from", async () => {
  const form = "https://www.google.com/about/careers/applications/apply/3479783e/review";
  const posting = "https://www.google.com/about/careers/applications/jobs/results/1368426569";
  const calls: { path: string; body: unknown }[] = [];
  const request = async ({ path, body }: { path: string; body: unknown }) => {
    calls.push({ path, body });
    return path.endsWith("/resolve") ? { ok: true, json: { fill_id: 7 } } : { ok: true, json: {} };
  };
  const store = new SubmissionStore(memory(), request, async () => "https://tracker.test");
  const sender = { tab: { id: 1 }, frameId: 0, url: form };

  await store.handle({ action: "arm", fillId: null, url: form, openedFrom: posting, title: "Apply", fields: [] }, sender);
  const done = await store.handle({ action: "confirm", fillId: null }, sender);

  assert.equal(done.state.status, "recorded");
  assert.deepEqual(calls.map((c) => c.path), ["user/apply/resolve", "user/apply/fills/7/submitted"]);
  assert.deepEqual(calls[0]?.body, { url: form, opened_from: posting, fields: [] });
});

// The bank learns from the click: 67 of the owner's filled forms (2026-11-01
// to 12-24) never showed a confirmation the extension recognised, and what
// was typed on them was lost. The board still waits for the confirmation.
test("clicking submit sends the answers before the site confirms", async () => {
  const form = "https://jobs.ashbyhq.com/acme/1/application";
  const calls: { path: string; body: unknown }[] = [];
  const request = async ({ path, body }: { path: string; body: unknown }) => {
    calls.push({ path, body });
    return { ok: true, json: {} };
  };
  const store = new SubmissionStore(memory(), request, async () => "https://tracker.test");
  const sender = { tab: { id: 1 }, frameId: 0, url: form };
  const fields = [{ key: "start", final: "Within two weeks", remember: true }];

  const armed = await store.handle({ action: "arm", fillId: 7, url: form, openedFrom: null, title: "Apply", fields }, sender);

  assert.equal(armed.state.status, "watching");
  assert.deepEqual(calls, [{ path: "user/apply/fills/7/attempted", body: { fields } }]);

  // A form submitted without Autofill has no fill and nothing to send.
  calls.length = 0;
  await store.handle({ action: "arm", fillId: null, url: form, openedFrom: null, title: "Apply", fields: [] }, { ...sender, frameId: 1 });
  assert.deepEqual(calls, []);
});

// SubmittedField.final is at most 20000 characters; the API answers a longer
// one with a 422 however often it is retried.
test("a value longer than the API accepts does not keep the submission from recording", async () => {
  const form = "https://jobs.ashbyhq.com/acme/1/application";
  const request = async ({ body }: { path: string; body: { fields: { final: string | null }[] } }) =>
    body.fields.some((f) => (f.final?.length ?? 0) > 20000) ? { ok: false, status: 422 } : { ok: true, json: {} };
  const store = new SubmissionStore(memory(), request, async () => "https://tracker.test");
  const sender = { tab: { id: 1 }, frameId: 0, url: form };
  const fields = [{ key: "cover", final: "c".repeat(25000), remember: false }, { key: "upload", final: null, remember: false }];

  await store.handle({ action: "arm", fillId: 7, url: form, openedFrom: null, title: "Apply", fields }, sender);
  const done = await store.handle({ action: "confirm", fillId: 7 }, sender);

  assert.equal(done.state.status, "recorded");
});
