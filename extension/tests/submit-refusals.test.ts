import { test } from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";
import { Operation } from "../runtime/operation";
import { createAdapter as greenhouse } from "../adapters/greenhouse.js";
import { createAdapter as ashby } from "../adapters/ashby.js";
import { createSubmissionTracker } from "../runtime/submission-tracker.js";
import type { AdapterContext } from "../adapters/types";

// Submits refused on 2026-12-02 with the email left blank: StubHub's
// Greenhouse form showed "Email is required." under the field, and Shield's
// Ashby form listed every missing field above the form.

function page(markup: string, url: string) {
  const window = new Window({ url });
  window.document.body.innerHTML = markup;
  for (const key of ["window", "document", "location", "Node", "HTMLElement", "Event", "MouseEvent", "KeyboardEvent", "FocusEvent", "CSS"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: key === "window" ? window : Reflect.get(window, key) });
  }
  const context: AdapterContext = { operation: new Operation(() => url, () => {}), profile: {}, getPublicJson: async () => ({ ok: false }) };
  return { window, context };
}

test("Greenhouse reads the message under a refused field", async () => {
  const { window, context } = page(
    '<form id="application-form"><label for="email">Email*</label><input id="email" aria-invalid="true">' +
      '<p id="email-error" class="helper-text helper-text--error">Email is required.</p>' +
      '<p id="phone-error" class="helper-text--error" style="display:none"></p></form>',
    "https://job-boards.eu.greenhouse.io/stubhubinc/jobs/5048778101",
  );
  assert.deepEqual(greenhouse(context).errors(), ["Email is required."]);
  await window.happyDOM.close();
});

test("Ashby reads the list above the form", async () => {
  const { window, context } = page(
    '<div class="_errorsContainer_1dcj3_77"><p>Your form needs corrections</p><ul class="_errors_1dcj3_77">' +
      '<li class="_error_1dcj3_77">Missing entry for required field: Email</li>' +
      '<li class="_error_1dcj3_77">Missing entry for required field: Preferred Work Location</li></ul></div>' +
      '<div class="ashby-application-form-field-entry"><label>Email</label><input></div>',
    "https://jobs.ashbyhq.com/shield/35c4e10c-ec77-46dd-b587-e847c9618a29/application",
  );
  assert.deepEqual(ashby(context).errors(), [
    "Missing entry for required field: Email",
    "Missing entry for required field: Preferred Work Location",
  ]);
  await window.happyDOM.close();
});

function tracker(errors: string[]) {
  const rendered: string[] = [];
  const submission = { status: "watching", startedAt: Date.now(), fillId: 7, url: "https://x.test/apply" };
  const t = createSubmissionTracker({
    on: () => {},
    reader: { ready: () => true, errors: () => errors, submitted: () => false, submitButton: () => null },
    surface: { ensure: () => {}, text: () => "", mark: () => {}, region: () => {} },
    lifecycle: { addEventListener: () => {}, setInterval: () => {} },
    send: async () => ({ ok: true }),
    render: (html: string) => rendered.push(html),
    mount: () => {},
    fieldByKey: () => null,
    getFill: () => null,
    getSubmission: () => submission,
    setSubmission: () => {},
    setVisibleView: () => {},
    setPanelUp: () => {},
    setMountedFor: () => {},
  });
  t.start();
  return rendered.join("\n");
}

test("a refused submit shows the site's errors, not a wait for confirmation", async () => {
  const { window } = page("<main></main>", "https://x.test/apply");
  const html = tracker(["Email is required."]);
  assert.match(html, /Not sent/);
  assert.match(html, /Email is required\./);
  assert.doesNotMatch(html, /I submitted this application/);
  await window.happyDOM.close();
});

test("a submit the site has not refused waits for its confirmation", async () => {
  const { window } = page("<main></main>", "https://x.test/apply");
  const html = tracker([]);
  assert.match(html, /Checking your submission/);
  await window.happyDOM.close();
});
