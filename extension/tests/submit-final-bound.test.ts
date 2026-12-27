import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { createSubmissionTracker } from "../runtime/submission-tracker.js";

// The bound the API declares, so the extension's copy cannot pass this while
// sending what the route refuses.
const schema = JSON.parse(readFileSync(join(import.meta.dirname, "..", "..", "openapi.json"), "utf8")).components.schemas.SubmittedField;
const FINAL_MAX: number = schema.properties.final.anyOf.find((s: { maxLength?: number }) => s.maxLength).maxLength;

test("a final value longer than the submit routes accept is cut to their bound", async () => {
  for (const [key, value] of Object.entries({ document: { title: "Apply" }, location: { href: "https://x.test/apply" } })) {
    Object.defineProperty(globalThis, key, { configurable: true, value });
  }
  const listeners = new Map<string, (event: unknown) => void>();
  const sent: { action?: string; fields?: { key: string; final: string | null }[] }[] = [];
  const pasted = "r".repeat(FINAL_MAX + 1);
  const button = { contains: () => true };
  createSubmissionTracker({
    on: () => {},
    reader: { ready: () => true, submitted: () => false, submitButton: () => button, current: (field: { held: string | null }) => field.held },
    surface: { ensure: () => {}, text: () => "", mark: () => {}, region: () => {} },
    lifecycle: { addEventListener: (_target: unknown, type: string, fn: (event: unknown) => void) => listeners.set(type, fn), setInterval: () => {} },
    send: async (message: { action?: string }) => { sent.push(message); return { ok: false }; },
    render: () => {},
    mount: () => {},
    fieldByKey: (key: string) => ({ held: key === "resume_text" ? pasted : key === "blank" ? "" : null }),
    getFill: () => ({ fill_id: 7, fields: [{ key: "resume_text", kind: "long" }, { key: "blank", kind: "text" }, { key: "gone", kind: "text" }] }),
    getSubmission: () => null,
    setSubmission: () => {},
    setVisibleView: () => {},
    setPanelUp: () => {},
    setMountedFor: () => {},
  }).start();
  listeners.get("click")!({ target: button });
  await new Promise((resolve) => setImmediate(resolve));
  const armed = sent.find((message) => message.action === "arm");
  assert.deepEqual(armed?.fields?.map((field) => field.final), [pasted.slice(0, FINAL_MAX), "", null]);
});
