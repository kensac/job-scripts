import { escapeHtml, workingStatus, TRY_AGAIN_BUTTON, UNCONNECTED_COPY, reconnectCopy } from "./panel-markup.js";

// A ceiling on the pages one Autofill click advances through, so a form whose
// Continue never reaches a Submit page cannot advance forever.
const MAX_AUTO_ADVANCE_STEP = 12;
// After Continue, poll for the form to change for up to ten seconds.
const PAGE_CHANGE_POLL_MS = 250;
const PAGE_CHANGE_POLLS = 40;
// The panel names at most this many of the fields the form refused.
const REFUSALS_SHOWN = 6;

// One page of autofill: confirm the server allows it, resolve every field,
// fill, ask the model for what is still blank, and decide whether to advance.
export function createPageFill({ openedFrom, state, render, operation, send, reader, featureAllowed, readFields, apiInOperation, apiField, on, runAutofill, fieldByKey, adapterContext, fetchPdf, fillEntry, waitForQuietForm, fillRevealedFields, isFilled, isModelAnswerable, askModel, refillLostValues, trackFilledJob, showFillResult, autoReport, pageSignature, prefs, formFingerprint, clickLikeAPerson, sleep }) {
  async function runPage() {
    state.visibleView = "flow";
    if (!(await confirmAutofillAllowed())) return;
    await pinRecipe();
    await readFields();
    if (!(await resolvePage())) return;
    await fillResolvedFields();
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

  // A config-driven reader runs from the table the API published for this
  // adapter when there is one, pinned for this fill; otherwise, and on any
  // failure, from the table bundled with the extension.
  async function pinRecipe() {
    state.recipeRevision = "bundled";
    if (!reader.useConfig) return;
    const recipeResult = await operation.wait(send({ kind: "recipe", adapter: reader.host }));
    if (recipeResult.ok && reader.useConfig(recipeResult.config.recipe)) {
      state.recipeRevision = recipeResult.config.revision.slice(0, 12);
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

  async function fetchResumeFile() {
    if (!(state.fill.resume && state.fill.resume.has_pdf && featureAllowed("resume_upload"))) return null;
    const pdfResult = await operation.wait(fetchPdf(`user/resumes/${state.fill.resume.id}/pdf`));
    return pdfResult.ok ? new File([new Uint8Array(pdfResult.bytes)], pdfResult.name, { type: "application/pdf" }) : null;
  }

  async function fillResolvedFields() {
    const file = await fetchResumeFile();
    // Upload before filling text and reread controls after DOM activity.
    // Never clear populated fields to force a save: an async form may save
    // the blank and skip restoring a value it still considers persisted.
    let attached = false;
    for (const entry of state.fill.fields) {
      if (entry.rung === "resume") attached = (await fillEntry(entry, null, file)) || attached;
    }
    if (attached) {
      await waitForQuietForm();
      await readFields();
    }
    for (const entry of state.fill.fields) {
      if (entry.rung !== "resume" && entry.value != null && !state.filled.get(entry.key)?.kept) await fillEntry(entry, entry.value, null);
    }
    await fillRevealedFields(file);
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
    if (featureAllowed("ai_suggestions")) await askModel(state.fill.fields.filter((e) => !isFilled(e) && isModelAnswerable(e)));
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
