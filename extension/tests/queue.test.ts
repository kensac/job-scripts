import { test } from "node:test";
import assert from "node:assert/strict";

import { ApplyQueue, QUEUE_STEP } from "../background/queue.js";
import { formatAge, formatPay, formatPlaces } from "../ui/posting-facts";
import { queueMiss } from "../ui/queue-copy.js";

function memory(initial: Record<string, unknown> = {}) {
  const values = new Map<string, unknown>(Object.entries(initial));
  return {
    values,
    async get(key: string | null) {
      return key === null ? Object.fromEntries(values) : { [key]: values.get(key) };
    },
    async set(entries: Record<string, unknown>) { for (const [k, v] of Object.entries(entries)) values.set(k, v); },
    async remove(keys: string | string[]) { for (const k of [keys].flat()) values.delete(k); },
  };
}

const node = (id: number) => ({ job_id: id, url: `https://jobs.lever.co/acme/${id}`, title: `Job ${id}` });

function server(ids: number[]) {
  const paths: string[] = [];
  const call = async ({ path, method, body }: { path: string; method?: string; body?: unknown }) => {
    paths.push(`${method || "GET"} ${path}${body ? ` ${JSON.stringify(body)}` : ""}`);
    if (method === "PATCH") return { ok: true, json: { ok: true } };
    const query = new URLSearchParams(path.split("?")[1]);
    const start = Number(query.get("after") || 0);
    const first = Number(query.get("first"));
    const nodes = ids.slice(start, start + first).map(node);
    return { ok: true, json: { nodes, page_info: { end_cursor: String(start + nodes.length), has_next_page: start + first < ids.length }, total_count: ids.length } };
  };
  return { call, paths };
}

function tabs() {
  const opened: { how: string; tabId?: number; url: string; active?: boolean }[] = [];
  return {
    opened,
    async update(tabId: number, { url }: { url: string }) { opened.push({ how: "update", tabId, url }); },
    async create({ url, active }: { url: string; active: boolean }) { opened.push({ how: "create", url, active }); },
  };
}

test("next opens the first posting not opened this session, in the same tab", async () => {
  const api = server([3, 2, 1]);
  const t = tabs();
  const queue = new ApplyQueue(memory({ "queue:opened": [3] }), api.call, ["ashby", "lever"], t);
  const res = await queue.handle({ action: "next" }, { tab: { id: 9, url: "https://example.com/" } });
  assert.equal(res.ok, true);
  assert.deepEqual(t.opened, [{ how: "update", tabId: 9, url: "https://jobs.lever.co/acme/2" }]);
  assert.match(api.paths[0]!, new RegExp(`first=${QUEUE_STEP}&ats=ashby%2Clever`));
  assert.deepEqual((await queue.handle({ action: "opened" }, {})).json, [3, 2]);
});

test("next skips the posting already in the tab and reads on past a full step", async () => {
  const ids = Array.from({ length: QUEUE_STEP + 1 }, (_, i) => 100 - i);
  const api = server(ids);
  const t = tabs();
  const opened = ids.slice(0, QUEUE_STEP - 1);
  const queue = new ApplyQueue(memory({ "queue:opened": opened }), api.call, ["lever"], t);
  const here = node(ids[QUEUE_STEP - 1]!).url + "/apply";
  await queue.next({ tabId: 1, tabUrl: here });
  assert.equal(t.opened[0]!.url, node(ids[QUEUE_STEP]!).url);
  assert.equal(api.paths.length, 2);
  assert.match(api.paths[1]!, new RegExp(`after=${QUEUE_STEP}`));
});

test("an exhausted queue and an empty one answer differently, and nothing opens", async () => {
  const t = tabs();
  const full = new ApplyQueue(memory({ "queue:opened": [1] }), server([1]).call, ["lever"], t);
  assert.deepEqual(await full.next({ tabId: 1, tabUrl: undefined }), { ok: false, empty: false, exhausted: true, total: 1 });
  const none = new ApplyQueue(memory(), server([]).call, ["lever"], t);
  assert.deepEqual(await none.next({ tabId: 1, tabUrl: undefined }), { ok: false, empty: true, exhausted: false, total: 0 });
  assert.equal(t.opened.length, 0);
  assert.equal(queueMiss({ exhausted: true }), "You have opened every job in your queue this session.");
  assert.match(queueMiss({ reconnect: "https://tracker.example/extension" }), /Set up the extension page/);
  assert.match(queueMiss({ reconnect: "chrome-extension://abc/options.html" }), /extension's options/);
});

test("a signed-out read passes through so the caller can say sign in", async () => {
  const call = async () => ({ ok: false, status: 401, signin: "https://tracker.example" });
  const queue = new ApplyQueue(memory(), call, ["lever"], tabs());
  const res = await queue.next({ tabId: 1, tabUrl: undefined });
  assert.equal(res.signin, "https://tracker.example");
  assert.equal(queueMiss(res), "Sign in to Job Tracker to read your apply queue.");
});

test("opening in the same tab drops a recorded receipt but keeps one still to save", async () => {
  const storage = memory({
    "submission:9:0": { status: "recorded" },
    "submission:9:3": { status: "confirmed" },
    "submission:8:0": { status: "recorded" },
  });
  const t = tabs();
  const queue = new ApplyQueue(storage, server([]).call, ["lever"], t);
  await queue.open({ job: node(5), tabId: 9, newTab: false });
  assert.deepEqual([...storage.values.keys()].filter((k) => k.startsWith("submission:")).sort(), ["submission:8:0", "submission:9:3"]);
  await queue.open({ job: node(6), tabId: 9, newTab: true });
  assert.deepEqual(t.opened.at(-1), { how: "create", url: node(6).url, active: false });
  assert.deepEqual((await queue.open({ job: { job_id: 1, url: "javascript:alert(1)" }, tabId: 9, newTab: false })).ok, false);
});

test("hide is the board's own hidden flag", async () => {
  const api = server([]);
  const queue = new ApplyQueue(memory(), api.call, ["lever"], tabs());
  await queue.handle({ action: "hide", jobId: 42 }, {});
  assert.deepEqual(api.paths, ['PATCH user/jobs/42 {"hidden":true}']);
});

test("posting facts read as a person says them", () => {
  assert.equal(formatPay({ comp_min: 140000, comp_max: 175000, comp_currency: "USD", comp_period: "yearly" }), "$140K–$175K a year");
  assert.equal(formatPay({ comp_min: 60, comp_max: 60, comp_currency: "USD", comp_period: "hourly" }), "$60 an hour");
  assert.equal(formatPay({ comp_max: 90000, comp_currency: "EUR" }), "€90K");
  assert.equal(formatPay({ comp_text: " DOE " }), "DOE");
  assert.equal(formatPay({}), "");
  const now = Date.parse("2026-11-29T12:00:00Z");
  assert.equal(formatAge("2026-11-29T01:00:00Z", now), "today");
  assert.equal(formatAge("2026-11-28T01:00:00Z", now), "yesterday");
  assert.equal(formatAge("2026-11-01T12:00:00Z", now), "4 weeks ago");
  assert.equal(formatPlaces(["A", "B", "C", "D"]), "A · B +2");
});
