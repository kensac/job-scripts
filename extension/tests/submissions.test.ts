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
