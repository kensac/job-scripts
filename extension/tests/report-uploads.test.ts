import { test } from "node:test";
import assert from "node:assert/strict";

import { ReportUploadQueue } from "../background/report-uploads.js";
import { storePageReport } from "../report-queue.js";
import { createApplicationReportCapture } from "../runtime/report-capture.js";

test("a failed report chunk remains queued and retries with the same upload id", async () => {
  const values = new Map<string, unknown>();
  const storage = {
    async set(entries: Record<string, unknown>) { for (const [key, value] of Object.entries(entries)) values.set(key, value); },
    async get(key: string) { return { [key]: values.get(key) }; },
    async getKeys() { return [...values.keys()]; },
    async remove(key: string) { values.delete(key); },
  };
  const parts = new Map<number, Uint8Array>();
  const started: string[] = [];
  let failPart = true;
  const request = async (path: string, method: string, body?: unknown, instance?: string) => {
    assert.equal(instance, "https://tracker.example");
    if (method === "POST" && path === "user/apply/report-uploads") {
      started.push((body as { id: string }).id);
      return { ok: true, json: { report_id: null } };
    }
    if (method === "PUT") {
      if (failPart) { failPart = false; return { ok: false, status: 503 }; }
      const index = Number(path.split("/").at(-1));
      parts.set(index, body as Uint8Array);
    }
    return { ok: true, json: { id: 7 } };
  };
  const queue = new ReportUploadQueue(storage, request, async () => "https://tracker.example");
  const page = { title: "Apply", fields: [{ key: "name" }], html: "🧭" + "x".repeat(2_100_000) };
  await storePageReport(storage, { url: "https://x.test/apply", note: "large", page });
  await queue.pump();
  assert.equal(values.size, 1);
  await queue.pump();
  assert.equal(values.size, 0);
  assert.equal(started[0], started[1]);
  const bytes = new Uint8Array([...parts.keys()].sort((a, b) => a - b).flatMap((index) => [...parts.get(index)!]));
  assert.deepEqual(JSON.parse(new TextDecoder().decode(bytes)), page);
});

test("capture keeps full field and page markup", () => {
  const originalDocument = globalThis.document;
  const originalChrome = globalThis.chrome;
  const box = { outerHTML: "<div>" + "f".repeat(5_000) + "</div>", parentElement: null,
    querySelector: () => null, contains: () => true };
  const body = { outerHTML: "<body>" + "p".repeat(500_000) + "</body>" };
  Object.assign(globalThis, { document: { title: "Apply", body }, chrome: { runtime: { getManifest: () => ({ version: "1" }) } } });
  try {
    const report = createApplicationReportCapture({
      reader: { host: "x.test", current: () => "" }, fieldContainer: () => box,
      apiField: () => ({ key: "name" }), fillTraces: new Map(), send: async () => ({ ok: true }),
      VERSION: "1", BUILD: "1", getFields: () => [{}], getFill: () => null,
      getReviewState: () => null, getFilled: () => new Map(), getLastError: () => null,
      getPolicy: () => null, getTableRevision: () => "none", getTiming: () => ({ click: 0 }),
    }).capture();
    assert.equal(report.fields[0].html, box.outerHTML);
    assert.equal(report.html, body.outerHTML);
  } finally {
    Object.assign(globalThis, { document: originalDocument, chrome: originalChrome });
  }
});

test("a report goes to the instance it was captured for, and waits while unconnected", async () => {
  const values = new Map<string, unknown>();
  const storage = {
    async set(entries: Record<string, unknown>) { for (const [key, value] of Object.entries(entries)) values.set(key, value); },
    async get(key: string) { return { [key]: values.get(key) }; },
    async getKeys() { return [...values.keys()]; },
    async remove(key: string) { values.delete(key); },
  };
  const sent: (string | undefined)[] = [];
  const request = async (path: string, _method: string, _body?: unknown, instance?: string) => {
    sent.push(instance);
    return path === "user/apply/report-uploads" ? { ok: true, json: { report_id: 3 } } : { ok: true, json: { id: 3 } };
  };
  let current: string | null = null;
  const queue = new ReportUploadQueue(storage, request, async () => current);
  const page = { title: "Apply", fields: [] };
  await storePageReport(storage, { url: "https://x.test/apply", note: "first", page });
  await queue.pump();
  assert.equal(values.size, 1, "nowhere to send it yet");
  assert.deepEqual(sent, []);
  current = "https://old-tracker.example";
  await storePageReport(storage, { url: "https://x.test/apply", note: "second", page });
  // What a switch does before it stores the new instance.
  await queue.claim(current);
  current = "https://new-tracker.example";
  await queue.pump();
  assert.equal(values.size, 0);
  assert.deepEqual(sent, ["https://old-tracker.example", "https://old-tracker.example"]);
});

test("a url or note longer than the API accepts does not strand the report", async () => {
  const values = new Map<string, unknown>();
  const storage = {
    async set(entries: Record<string, unknown>) { for (const [key, value] of Object.entries(entries)) values.set(key, value); },
    async get(key: string) { return { [key]: values.get(key) }; },
    async getKeys() { return [...values.keys()]; },
    async remove(key: string) { values.delete(key); },
  };
  // The start route's bounds, as ReportUploadStart declares them.
  const request = async (path: string, _method: string, body?: unknown) => {
    if (path !== "user/apply/report-uploads") return { ok: true, json: { id: 5 } };
    const { url, note } = body as { url: string; note: string };
    return url.length > 2000 || note.length > 4000 ? { ok: false, status: 422 } : { ok: true, json: { report_id: null } };
  };
  const queue = new ReportUploadQueue(storage, request, async () => "https://tracker.example");
  await storePageReport(storage, { url: "https://x.test/apply?state=" + "s".repeat(2500), note: "n".repeat(5000), page: { title: "Apply", fields: [] } });
  await queue.pump();
  assert.equal(values.size, 0);
});
