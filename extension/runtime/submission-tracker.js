import { escapeHtml, workingStatus, PAIR_BY_HAND_COPY } from "./panel-markup.js";
import { queueMiss } from "../ui/queue-copy.js";
import { pairsByHand } from "../background/instance.js";

// After this long without a confirmation signal, the panel offers the person
// a way to confirm a success the page did not announce. Watching continues.
const CONFIRMATION_OVERDUE_MS = 30000;
// How often the page is checked for the form, a confirmation, or a move away.
const WATCH_INTERVAL_MS = 700;
// How many of the site's refusal messages the panel lists; the rest are on
// the form itself.
const REFUSALS_SHOWN = 6;
// The submit routes' bound on one final value (SubmittedField in
// src/api/routers/apply.py). One value over it is a 422 for the whole
// request, on every retry, so the submission would never be recorded.
const FINAL_MAX = 20000;
// The ATS's own words for a received application, read when the reader has
// no submitted() signal of its own for the page.
const CONFIRMED = /thanks? (you )?for (applying|your application)|application (has been )?(received|submitted)|we('ve| have) received your application|we got your application|successfully submitted/i;

// The person's submission attempt: armed by their own click or form submit,
// watched until the ATS confirms it, then recorded by the background worker.
export function createSubmissionTracker({ on, reader, surface, lifecycle, send, render, mount, fieldByKey, openedFrom = () => null, getFill, getSubmission, setSubmission, setVisibleView, setPanelUp, setMountedFor }) {
  let submission = getSubmission();
  let submissionBusy = false;
  let submissionView = null;
  let clearingSubmission = false;

  // The values on the form when the person submits, each marked with
  // whether the answer bank should learn it.
  function finalFieldValues() {
    return getFill().fields.map((entry) => {
      const field = fieldByKey(entry.key);
      const value = field ? reader.current(field) : null;
      const typed = (value || "") !== (entry.shown ?? entry.value ?? "");
      return {
        key: entry.key,
        final: value && value.slice(0, FINAL_MAX),
        // What the person typed or picked, and a model answer they left in
        // place. Never free text: that is per job, and the drafts cover it.
        remember: !!value && (typed || entry.rung === "ai") && entry.kind !== "long" && entry.kind !== "file",
      };
    });
  }

  const confirmationVisible = () => {
    if (reader.submitted()) return true;
    const pageText = document.body.innerText.replace(surface.text(), "");
    return !reader.ready() && CONFIRMED.test(pageText);
  };

  // Adopts the worker's copy of the attempt and repaints from it.
  function adoptSubmission(state) {
    submission = state;
    setSubmission(submission);
    submissionView = null;
  }

  // Forgets the attempt here once the worker has cleared it.
  function forgetSubmission() {
    adoptSubmission(null);
    setMountedFor(null);
  }

  // The site's own refusal of the attempt: the form still on the page and
  // the reader's errors on it. StubHub (Greenhouse) and Shield (Ashby)
  // refused submits without an email on 2026-12-02 while the panel said it
  // was waiting for a confirmation and offered "I submitted this application".
  const refusals = () => (submission?.status === "watching" && reader.ready() && reader.errors ? reader.errors() : []);

  function showSubmission() {
    if (!submission) return;
    setVisibleView("submission");
    setPanelUp(true);
    surface.ensure();
    const overdue = Date.now() - submission.startedAt >= CONFIRMATION_OVERDUE_MS;
    const refused = refusals();
    const view = `${submission.status}:${overdue}:${submission.result?.status || ""}:${refused.join("|")}`;
    if (view === submissionView) return;
    submissionView = view;
    if (submission.status === "recorded") {
      render(`<div class="result-heading"><span class="eyebrow">Submission recorded</span><h4>${submission.result.json.job_id ? "Saved to your board" : "Application recorded"}</h4><p>${submission.result.json.job_id ? "Your job is marked Application Submitted." : "This submission is saved in your application history. No matching board job was found, so no board status changed."}</p></div><button id="jt-next-job" class="primary">Open the next job in your queue <span aria-hidden="true">→</span></button><div id="jt-next-note" role="status"></div>`);
      on("click", "jt-next-job", openNextJob);
    } else if (submission.status === "confirmed") {
      render(`<div class="result-heading"><span class="eyebrow">Submitted · not yet recorded</span><h4>Save your submission</h4><p>The application was confirmed, but Job Tracker has not saved it yet. Retrying will not submit the application again.</p></div><button id="jt-retry-record" class="primary">Retry saving</button>${submission.result?.reconnect ? (pairsByHand(submission.result.reconnect) ? `<p>${PAIR_BY_HAND_COPY}, then retry.</p>` : `<p><a href="${escapeHtml(submission.result.reconnect)}" target="_blank" rel="noopener noreferrer">Reconnect the extension to Job Tracker</a>, then retry.</p>`) : submission.result?.signin ? `<p><a href="${escapeHtml(submission.result.signin)}" target="_blank" rel="noopener noreferrer">Sign in to Job Tracker</a>, then retry.</p>` : ""}`);
      on("click", "jt-retry-record", () => confirmSubmission("retry"));
    } else if (refused.length) {
      render(`<div class="result-heading"><span class="eyebrow">Not sent</span><h4>The form needs corrections</h4><p>The application site refused the submission. Fix these, then submit again:</p></div><ul class="refusals">${refused.slice(0, REFUSALS_SHOWN).map((e) => `<li>${escapeHtml(e)}</li>`).join("")}</ul><button id="jt-dismiss-attempt" class="primary">Back to autofill</button>`);
      on("click", "jt-dismiss-attempt", async () => {
        const res = await send({ kind: "submission", action: "clear", fillId: submission.fillId });
        if (!res.ok) return;
        forgetSubmission();
        mount();
      });
    } else {
      render(`${workingStatus(
        overdue ? "Still awaiting confirmation" : "Checking your submission",
        overdue ? "If the form shows errors, correct them and submit again. If it succeeded, you can confirm it below." : "Waiting for the application site to confirm success. Your board has not changed yet.",
      )}<button id="jt-confirm-record" class="primary">I submitted this application</button><button id="jt-dismiss-attempt">Back to autofill</button>`);
      on("click", "jt-confirm-record", () => confirmSubmission("confirm"));
      on("click", "jt-dismiss-attempt", async () => {
        const res = await send({ kind: "submission", action: "clear", fillId: submission.fillId });
        if (!res.ok) return;
        forgetSubmission();
        mount();
      });
    }
  }

  // The worker opens it in this tab, so on success this page is gone; only
  // an answer that opened nothing comes back to be said.
  async function openNextJob() {
    surface.mark("jt-next-job", { disabled: true });
    const res = await send({ kind: "queue", action: "next" });
    if (res.ok) return;
    surface.mark("jt-next-job", { disabled: false });
    surface.region("jt-next-note", `<p class="muted">${escapeHtml(queueMiss(res))}</p>`);
  }

  async function confirmSubmission(action) {
    if (!submission || submissionBusy) return;
    submissionBusy = true;
    for (const id of ["jt-retry-record", "jt-confirm-record"]) surface.mark(id, { disabled: true });
    const res = await send({ kind: "submission", action, fillId: submission.fillId });
    submissionBusy = false;
    if (res.ok) adoptSubmission(res.state);
    else {
      // The worker may have saved the receipt before its reply was lost.
      const saved = await send({ kind: "submission", action: "get" });
      if (!(saved.ok && saved.state)) {
        render(`<p class="warn">Could not reach the extension. Reload this page to recover the saved submission attempt.</p>`);
        return;
      }
      adoptSubmission(saved.state);
    }
    showSubmission();
  }

  const armSubmission = async () => {
    if (submissionBusy) return;
    submissionBusy = true;
    // The opener goes with the attempt: a form submitted without Autofill has
    // no fill, and the worker's lookup needs it to find the posting behind a
    // form url that names none (Google's apply/<uuid>).
    const res = await send({ kind: "submission", action: "arm", fillId: getFill()?.fill_id || null, url: location.href, openedFrom: openedFrom(), title: document.title, fields: getFill() ? finalFieldValues() : [] });
    submissionBusy = false;
    if (res.ok) {
      adoptSubmission(res.state);
      showSubmission();
    } else {
      render(`<p class="warn">Could not start submission tracking. ${res.stale ? "Reload this page to reconnect the extension." : "Your application can still submit, but its board status may need updating manually."}</p>`);
    }
  };

  function start() {
    lifecycle.addEventListener(document, "click", (ev) => {
      const button = reader.submitButton();
      if (button?.contains(ev.target)) armSubmission();
    }, true);
    lifecycle.addEventListener(document, "submit", (ev) => {
      const button = reader.submitButton();
      if (button && ev.target === button.form) armSubmission();
    }, true);

    // A single-page app changes the url and the page without a load, so the
    // form is watched for rather than assumed at load time.
    if (submission) {
      showSubmission();
      if (submission.status === "confirmed") confirmSubmission("retry");
    } else mount();
    lifecycle.setInterval(async () => {
      // An unconfirmed attempt is dropped once the person is on another
      // application form.
      if (submission && submission.status !== "confirmed" && reader.ready() && new URL(submission.url).pathname !== location.pathname) {
        if (clearingSubmission || submissionBusy) return;
        clearingSubmission = true;
        await send({ kind: "submission", action: "clear", fillId: submission.fillId });
        forgetSubmission();
        clearingSubmission = false;
      }
      if (submission) {
        if (submission.status === "watching" && confirmationVisible()) confirmSubmission("confirm");
        else showSubmission();
      } else mount();
    }, WATCH_INTERVAL_MS);
  }
  return { start };
}
