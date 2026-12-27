import { escapeHtml, workingStatus, TRY_AGAIN_BUTTON, UNCONNECTED_COPY, reconnectCopy } from "./panel-markup.js";

// A ceiling on the pages one Autofill click advances through, so a form whose
// Continue never reaches a Submit page cannot advance forever.
const MAX_AUTO_ADVANCE_STEP = 12;
// After Continue, poll for the form to change for up to ten seconds.
const PAGE_CHANGE_POLL_MS = 250;
const PAGE_CHANGE_POLLS = 40;
// The panel names at most this many of the fields the form refused.
const REFUSALS_SHOWN = 6;
// The suggest route's bound on a hint (SuggestField in
// src/api/routers/apply_routes/suggestions.py). A hint is a saved answer of
// any length, and one over the bound is a 422 that leaves every field of the
// call unanswered.
const HINT_MAX = 200;

/** One resolved entry as the suggest route takes it. */
export const suggestField = (e) => ({ key: e.key, label: e.label || e.key, kind: e.kind, options: e.options, hint: e.hint?.slice(0, HINT_MAX) });

// One page of autofill: confirm the server allows it, resolve every field,
// fill, ask the model for what is still blank, and decide whether to advance.
export function createPageFill({ openedFrom, state, render, operation, send, reader, featureAllowed, readFields, apiInOperation, apiField, on, runAutofill, fieldByKey, adapterContext, fetchPdf, fillEntry, waitForQuietForm, fillRevealedFields, isFilled, isModelAnswerable, askModel, applyModelAnswers, refillLostValues, settleForm, settleSaves, trackFilledJob, showFillResult, autoReport, pageSignature, prefs, formFingerprint, clickLikeAPerson, sleep, timing, knownResume }) {
  // The resume download started at the click, when the panel's context
  // already named the resume, so it runs beside the policy and resolve calls.
  let prefetched = null;

  async function runPage() {
    state.visibleView = "flow";
    timing.start();
    const resume = knownResume();
    prefetched = resume?.has_pdf ? { id: resume.id, pdf: downloadResume(resume.id) } : null;
    if (!(await confirmAutofillAllowed())) return;
    timing.mark("policy");
    await pinTable();
    await readFields();
    timing.mark("read");
    if (!(await resolvePage())) return;
    timing.mark("resolved");
    await fillResolvedFields();
    timing.mark("done");
    showFillResult();
    await autoReport(`filled page ${state.step + 1}`);
    state.filledPageSignature = pageSignature();
    if (await advanceToNextPage()) return runPage();
  }

  // Refreshes the server's switches for this fill. False when autofill is
  // off or its state could not be confirmed; the panel then says which.
  async function confirmAutofillAllowed() {
    render(workingStatus("Checking autofill is on", "Reading the extension's configuration for this site…"));
    const policyResult = await operation.wait(send({ kind: "policy", adapter: reader.host || "unknown" }));
    if (!policyResult.ok) {
      // Nothing valid cached and nothing fresh: new automation pauses, the
      // person keeps the page, manual Submit tracking and reporting.
      state.policy = null;
      render(`<div class="result-heading"><span class="eyebrow">Autofill paused</span><h4>Could not confirm autofill is enabled</h4><p>Job Tracker could not load the extension's configuration for this site${policyResult.reason ? ` (${escapeHtml(String(policyResult.reason))})` : ""}. Your application is still here to fill by hand; reporting and submission tracking still work.</p></div>${TRY_AGAIN_BUTTON}`);
      on("click", "jt-autofill", runAutofill);
      return false;
    }
    state.policy = policyResult.config;
    if (!featureAllowed("autofill")) {
      const why = state.policy.features.autofill.reason === "ADAPTER_DISABLED" ? "for this job site" : "for now";
      render(`<div class="result-heading"><span class="eyebrow">Autofill switched off</span><h4>Autofill is turned off ${why}</h4><p>Job Tracker has paused automatic filling here. You can complete the form yourself; reporting and submission tracking still work.</p></div>`);
      return false;
    }
    return true;
  }

  // A table reader runs from the form table the API published for its
  // system when there is one, pinned for this fill; otherwise, and on any
  // failure, from the table bundled with the extension.
  async function pinTable() {
    state.tableRevision = "bundled";
    if (!reader.useTable) return;
    const tableResult = await operation.wait(send({ kind: "table", system: reader.host }));
    if (tableResult.ok && reader.useTable(tableResult.config.table)) {
      state.tableRevision = tableResult.config.revision.slice(0, 12);
    }
  }

  // Asks the API what goes in each field read from the page and starts the
  // fill record from the answer. False when the API could not answer.
  async function resolvePage() {
    render(workingStatus("Filling your application", `Matching ${state.fields.length} form items with your profile and saved answers…`));
    const resolved = await apiInOperation("user/apply/resolve", "POST", {
      url: location.href,
      opened_from: openedFrom(),
      fields: state.fields.map(apiField),
      step: state.step,
      fill_id: state.fill?.fill_id || null,
      resume_open: true,
    });
    if (!resolved.ok) {
      showResolveFailure(resolved);
      return false;
    }
    state.fill = resolved.json;
    state.filled = new Map();
    state.reviewState = null;
    state.reviewMessage = "";
    for (const entry of state.fill.fields) {
      const field = fieldByKey(entry.key);
      const current = field && reader.current(field);
      if (current) state.filled.set(entry.key, { ok: true, value: current, kept: true });
    }
    // A field the reader leaves to the person is never offered to the model.
    for (const entry of state.fill.fields) if (fieldByKey(entry.key)?._person) entry.never_ai = true;
    // Repeated groups are filled from the profile's rows, not a value.
    adapterContext.profile = state.fill.profile || {};
    return true;
  }

  function showResolveFailure(resolved) {
    state.lastError = resolved;
    if (resolved.stale) {
      render(`<p class="warn">Job Tracker Apply was updated. Reload this page to continue.</p>`);
      return;
    }
    if (resolved.reconnect) {
      render(`<div class="result-heading"><span class="eyebrow">Reconnect needed</span><h4>Reconnect to Job Tracker</h4><p>${reconnectCopy(resolved.reconnect)}</p></div>${TRY_AGAIN_BUTTON}`);
      on("click", "jt-autofill", runAutofill);
      return;
    }
    if (resolved.unconnected) {
      render(`<div class="result-heading"><span class="eyebrow">Not connected</span><h4>Connect to your Job Tracker</h4><p>${UNCONNECTED_COPY}</p></div>${TRY_AGAIN_BUTTON}`);
      on("click", "jt-autofill", runAutofill);
      return;
    }
    render(
      resolved.signin
        ? `<div class="result-heading"><span class="eyebrow">Sign-in needed</span><h4>Connect to Job Tracker</h4><p><a href="${escapeHtml(resolved.signin)}" target="_blank" rel="noopener noreferrer">Open Job Tracker</a> and sign in, then return here.</p></div>${TRY_AGAIN_BUTTON}`
        : `<div class="result-heading"><span class="eyebrow">Could not fill this page</span><h4>Let's try that again</h4><p>Job Tracker could not load your answers. Your application is still here.</p></div>${TRY_AGAIN_BUTTON}<details class="help"><summary>Error details</summary><p class="warn">${escapeHtml(resolved.status)}: ${escapeHtml(JSON.stringify(resolved.json || resolved.error))}</p></details>`,
    );
    on("click", "jt-autofill", runAutofill);
  }

  // The resume's bytes, fetched while the page is filled. Never rejects: a
  // resume that cannot be fetched is a resume not attached.
  const downloadResume = (id) => fetchPdf(`user/resumes/${id}/pdf`).catch(() => ({ ok: false }));
  async function fetchResumeFile() {
    const resume = state.fill.resume;
    if (!(resume && resume.has_pdf && featureAllowed("resume_upload"))) return null;
    const pdfResult = await (prefetched?.id === resume.id ? prefetched.pdf : downloadResume(resume.id));
    return pdfResult.ok ? new File([new Uint8Array(pdfResult.bytes)], pdfResult.name, { type: "application/pdf" }) : null;
  }

  // What the model is asked, once per field: the rules' blanks as soon as
  // the page is resolved, so it drafts while the rest fills, and after the
  // fill only what is new (a field the form revealed, an answer it refused).
  function askModelOnce(asked, blank) {
    if (!featureAllowed("ai_suggestions")) return null;
    const entries = state.fill.fields.filter((e) => !asked.has(e.key) && blank(e) && isModelAnswerable(e));
    for (const e of entries) asked.add(e.key);
    return askModel(entries);
  }

  // Everything independent starts at once: the resume download and the
  // model's call go out the moment the page is resolved, and the rules'
  // answers fill while they are in flight.
  async function fillResolvedFields() {
    const resume = fetchResumeFile();
    const asked = new Set();
    const early = askModelOnce(asked, (e) => e.value == null && e.rung !== "resume" && !isFilled(e));
    // Upload before filling text and reread controls after DOM activity.
    // Never clear populated fields to force a save: an async form may save
    // the blank and skip restoring a value it still considers persisted.
    let file = null;
    if (state.fill.fields.some((entry) => entry.rung === "resume")) {
      file = await operation.wait(resume);
      let attached = false;
      for (const entry of state.fill.fields) {
        if (entry.rung === "resume") attached = (await fillEntry(entry, null, file)) || attached;
      }
      if (attached) {
        // A site that confirms its saves says when the upload is done; any
        // other is given a still form.
        if (reader.settle) await settleForm();
        else await waitForQuietForm();
        await readFields();
      }
      timing.mark("resume");
    }
    for (const entry of state.fill.fields) {
      if (entry.rung !== "resume" && entry.value != null && !state.filled.get(entry.key)?.kept) await fillEntry(entry, entry.value, null);
    }
    timing.mark("written");
    await fillRevealedFields(file);
    timing.mark("saved");
    // A search-backed picker that showed options nothing matched: the
    // model chooses among what was on offer, with the profile's value as
    // the hint, and its pick goes back through the reader as an exact.
    for (const entry of state.fill.fields) {
      const field = fieldByKey(entry.key);
      if (!isFilled(entry) && field && field._seen && field._seen.length) {
        entry.options = field._seen;
        entry.hint = entry.hint || entry.value || undefined;
        if (entry.kind === "text") entry.kind = "select";
      }
    }
    const late = askModelOnce(asked, (e) => !isFilled(e));
    await applyModelAnswers(early);
    await applyModelAnswers(late);
    if (early || late) {
      await settleSaves();
      timing.mark("model");
    }
    await refillLostValues();
    if (state.fill.fields.some(isFilled)) await trackFilledJob();
  }

  // A form that spans pages: when this page has a Continue and no Submit,
  // go on to the next page and fill it too, until the page that submits.
  // Continue is not Submit; the person still clicks that. True when the
  // form moved to a new page that is ready to fill.
  async function advanceToNextPage() {
    if (!(prefs.autoAdvance && featureAllowed("auto_advance") && reader.nextButton && !reader.submitButton() && reader.nextButton() && state.step < MAX_AUTO_ADVANCE_STEP)) return false;
    // Only a complete page is advanced: a required field still blank is
    // the person's to fill first (Workday, 2026-09-08: Continue pressed
    // with five required fields blank, and the page listed them).
    const blank = state.fill.fields.filter((e) => e.required && !isFilled(e) && e.kind !== "group");
    if (blank.length) {
      state.fill.stopped = `This page still needs ${blank.length} required field${blank.length === 1 ? "" : "s"}; fill them and press Continue yourself, or Fill again.`;
      showFillResult();
      return false;
    }
    const before = formFingerprint();
    clickLikeAPerson(reader.nextButton());
    for (let i = 0; i < PAGE_CHANGE_POLLS && formFingerprint() === before; i++) await sleep(PAGE_CHANGE_POLL_MS);
    await waitForQuietForm();
    // The page's own verdict: a reader that can read the validation
    // scope lists the fields the form refused, and the loop stops there.
    const errors = reader.errors ? reader.errors() : [];
    if (errors.length) {
      state.fill.stopped = `The form refused the page: ${errors.slice(0, REFUSALS_SHOWN).join("; ")}.`;
      showFillResult();
      await autoReport("page refused");
      return false;
    }
    if (!reader.ready()) return false;
    state.step += 1;
    state.fields = await reader.read();
    state.fill = null;
    return true;
  }

  return runPage;
}
