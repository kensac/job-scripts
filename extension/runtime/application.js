import { panelSurface } from "../ui/panel.js";
import { toWorker } from "./worker";
import { isStopped } from "./operation";
import { createApplicationPreferences } from "./preferences";
import { createApplicationReportCapture } from "./report-capture";
import { createSubmissionTracker } from "./submission-tracker";
import { createApplicationReview } from "./answer-review";
import { createApplicationContext } from "./application-context";
import { createPageFill } from "./page-fill";
import { createOpenedFrom } from "./opened-from";
import { createReportPanel } from "./report-panel";
import { createPanelShell } from "./panel-shell";
import { createFillTiming } from "./fill-timing.js";
import { escapeHtml, workingStatus } from "./panel-markup.js";

// The model is asked about these; free text has the drafts, and a file
// or a date picker is the person's.
const MODEL_ANSWERABLE_KINDS = new Set(["text", "number", "select", "yesno", "multiselect"]);
// The form is quiet when its fingerprint holds for `checks` reads in a row,
// one every QUIET_CHECK_MS, giving up after QUIET_MAX_MS on a form that
// never stops changing. After an upload the site gives no receipt for, the
// form is given 1.5 seconds of stillness (an upload is several requests with
// still moments between them); once the site has confirmed the saves of
// what was written (reader.settle), only the render they cause is left.
const QUIET_CHECK_MS = 50;
const QUIET_AFTER_UPLOAD = 30;
const QUIET_AFTER_SAVES = 3;
const QUIET_MAX_MS = 8000;
// A field answered can reveal another, which can reveal another; the form is
// read again for new fields this many times after a fill pass.
const REVEAL_ROUNDS = 3;

// The generic half of the extension. It runs on every page of an ATS
// host, watches for the application form to appear (the ATS is a single-
// page app, so the posting page becomes the form without a reload), and
// offers one button: Autofill. On the click it asks the API what goes in
// each field, fills, asks the model once for what is still blank, and
// shows what was filled and what was not. When the person clicks the
// form's own submit button and the ATS confirms, the final values go
// back so the bank and the ledger learn. It never clicks submit itself.
// The report button sends the page as the extension saw it, with a note.
export async function startApplication(adapter, adapterContext, lifecycle) {
  const operation = adapterContext.operation;
  // THE PANEL IS NOT ALWAYS IN THIS FRAME. The flow stays beside the form,
  // whose DOM it reads and fills; an embedded form's panel goes to the top
  // frame (README, "Where the panel sits"). `surface` is the same object
  // either way, and every call is one way. Nothing is read back across a frame.
  const embedded = window.top !== window.self;

  const reader = adapter || { ready: () => false, submitButton: () => null, submitted: () => false };
  // Stamped into every report, so a report from a build the person has not
  // reloaded yet is told apart from a bug (reports 9 to 11, 2026-09-08). The
  // build writes version, commit and day into version_name (build-version.ts).
  const BUILD = (() => { try { const m = chrome.runtime.getManifest(); return m.version_name || m.version; } catch (_) { return "unknown"; } })();

  // A message to the extension's background worker; one the worker cannot
  // take comes back stale, which the panel turns into "reload this page".
  const send = toWorker;
  const api = (path, method, body) => send({ path, method, body });
  const fetchPdf = (path) => send({ kind: "pdf", path });
  const apiInOperation = (path, method, body) => operation.wait(api(path, method, body));

  // Bound by id rather than by node, so a repaint never loses a handler and
  // the same registration works whether the control is in this document or
  // in the top frame's. Every event carries the panel's input values, which
  // is what makes the remote surface one way.
  const handlers = new Map();
  const on = (type, id, fn) => handlers.set(`${type}:${id}`, fn);
  function dispatch(event) {
    const { type, id, values } = event;
    if (type === "review") return reviewAction(event);
    const fn = handlers.get(`${type}:${id}`);
    if (fn) fn(values || {});
  }

  // The panel in the top frame: the background worker puts panel.js there and
  // relays each operation, because two content scripts in one tab cannot
  // speak to each other directly. text() is empty rather than remote,
  // because a panel in another document is not in this one's innerText.
  const remoteSurface = () => {
    const op = (name, ...args) => send({ kind: "panel", op: name, args });
    return {
      paint: (...a) => op("paint", ...a),
      region: (...a) => op("region", ...a),
      mark: (...a) => op("mark", ...a),
      ensure: () => op("ensure"),
      remove: () => op("remove"),
      review: (...a) => op("review", ...a),
      appearance: (...a) => op("appearance", ...a),
      text: () => "",
    };
  };
  const surface = embedded ? remoteSurface() : panelSurface().create(dispatch);
  lifecycle.onInvalidated?.(() => { operation.stop(); surface.remove(); });
  if (embedded) {
    const panelEvent = (msg, _sender, reply) => {
      if (!msg || msg.kind !== "panel-event") return;
      dispatch(msg.event);
      reply({ ok: true });
    };
    chrome.runtime.onMessage.addListener(panelEvent);
    lifecycle.onInvalidated?.(() => chrome.runtime.onMessage.removeListener(panelEvent));
  }
  let submission = (await send({ kind: "submission", action: "get" })).state || null;
  if (lifecycle.isInvalid) return;
  if (submission && submission.status !== "confirmed" && reader.ready() && new URL(submission.url).pathname !== location.pathname) {
    await send({ kind: "submission", action: "clear", fillId: submission.fillId });
    submission = null;
  }
  if (!adapter && !submission) return;
  const sleep = (ms) => operation.sleep(ms);
  const timing = createFillTiming();
  const { prefs, savePref, load: loadPreferences } = createApplicationPreferences(api);
  await loadPreferences();
  if (lifecycle.isInvalid) return;
  // Consents are filled like everything else: the extension relays the
  // consent of the one person it fills for, who asked for exactly that.
  // With the switch on, the free-text boxes go to the model as well (the
  // drafts cover the ones the board knew about). The admin's never-fill
  // list (location, for one) is applied by the API, which names the
  // fields it kept back so the panel lists them as the person's.
  const isModelAnswerable = (e) => !e.never_ai && (MODEL_ANSWERABLE_KINDS.has(e.kind) || (prefs.aiAll && e.kind === "long"));

  let panelUp = false;
  let step = 0;
  let fields = [];
  let fill = null;
  let filled = new Map();
  let reviewState = null;
  let reviewMessage = "";
  const editedByPerson = new Set();
  let sawHumanGesture = false;
  let lastError = null;
  // The server's switches, pinned per fill (docs/agents/frontend.md, #494):
  // refreshed before each Autofill, held for that fill, nothing without it.
  let policy = null;
  // Which form table this fill ran from: the published revision, or "bundled".
  let tableRevision = "bundled";
  const featureAllowed = (name) => !!(policy && policy.features && policy.features[name] && policy.features[name].allowed);
  const VERSION = (() => { try { return chrome.runtime.getManifest().version; } catch (_) { return "unknown"; } })();
  let mountedFor = null;

  const { THEME_NEXT, themeIcon, themeTitle, render, operationControls } = createPanelShell({ prefs, surface, operation, getPanelUp: () => panelUp, getSubmission: () => submission, getApplicationContext: () => applicationContext });

  operation.subscribe(() => { surface.region("jt-operation", operationControls()); drawReview(); });
  on("click", "jt-pause", () => operation.state === "paused" ? operation.resume() : operation.pause());
  on("click", "jt-stop", () => operation.stop());

  async function runOperation(task) {
    if (operation.busy) return;
    sawHumanGesture = false;
    operation.start();
    try {
      await task();
    } catch (error) {
      lastError = String(error);
      if (fill) {
        fill.stopped = isStopped(error)
          ? "Autofill stopped. Nothing else will be filled. Correct anything you need, then submit: your submission is still recorded."
          : "Autofill could not finish. Your existing answers are still on the form. You can try again.";
        showFillResult();
      } else {
        showAutofillOffer(isStopped(error) ? "Autofill stopped. Nothing further will be filled." : "Could not fill this page. You can try again.");
      }
    } finally {
      filledPageSignature = pageSignature();
      operation.finish();
    }
  }

  on("click", "jt-report-btn", () => reportPanel.reportForm());
  on("change", "jt-ai-all", (values) => savePref("aiAll", (prefs.aiAll = !!values["jt-ai-all"])));
  on("change", "jt-advance", (values) => savePref("autoAdvance", (prefs.autoAdvance = !!values["jt-advance"])));
  // The theme: data-jt-theme="light" or "dark" for an explicit choice, and
  // no attribute at all for "system", which follows prefers-color-scheme in
  // panel.css. The button cycles light, dark, system and names the next.
  on("click", "jt-theme", () => {
    prefs.theme = THEME_NEXT[String(prefs.theme)];
    savePref("theme", prefs.theme);
    surface.appearance({ theme: prefs.theme, collapsed: prefs.collapsed });
    surface.mark("jt-theme", { text: themeIcon(prefs.theme), label: themeTitle(prefs.theme) });
  });
  function toggleCollapsed() {
    prefs.collapsed = !prefs.collapsed;
    savePref("collapsed", prefs.collapsed);
    surface.appearance({ theme: prefs.theme, collapsed: prefs.collapsed });
    surface.mark("jt-min", { text: prefs.collapsed ? "+" : "−", label: prefs.collapsed ? "Expand panel" : "Minimise panel", expanded: !prefs.collapsed });
  }
  on("click", "jt-min", toggleCollapsed);

  // Underscore keys are the reader's DOM handles; the API never sees them.
  const apiField = (f) => Object.fromEntries(Object.entries(f).filter(([k]) => !k.startsWith("_")));
  const fieldContainer = (f) => f._box || (f._ctl && (f._ctl.closest("fieldset, .field, .application-question, .select-shell") || f._ctl.parentElement)) || null;
  const isOnScreen = (f) => {
    const node = f._el || f._ctl || f._box;
    return !!node?.isConnected && node.getClientRects().length > 0;
  };
  const fieldByKey = (key) => fields.find((f) => f.key === key);
  const entryByKey = (key) => fill.fields.find((e) => e.key === key);
  const readFields = async () => {
    fields = await reader.read();
  };
  const fieldsHolding = (target) => fields.filter((field) =>
    [field._el, field._ctl, field._box, ...(field._inputs || [])].some(node => node instanceof Element && (node === target || node.contains(target))));
  const protectManualEdit = (event) => {
    if (!event.isTrusted || !(event.target instanceof HTMLElement) || event.target.id === "jt-apply-host") return;
    if (event.type === "beforeinput") sawHumanGesture = true;
    if (!sawHumanGesture) return;
    for (const field of fieldsHolding(event.target)) editedByPerson.add(field.key);
    if (operation.active) operation.stop();
    drawReview();
  };
  // A press into a text control is the person starting to edit it. Their
  // first keystroke comes later, and a write landing in between is mixed
  // with what they type, so the press itself stops automation and keeps
  // that field theirs. Choice controls report their own change event.
  const TEXT_ENTRY = 'textarea, select, [role="combobox"], [contenteditable=""], [contenteditable="true"], input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=submit]):not([type=button]):not([type=reset]):not([type=image])';
  // HTMLElement.click() produces trusted checkbox input/change events in
  // Chromium. Only a preceding human gesture or trusted beforeinput proves
  // an edit came from the person rather than the adapter's click.
  for (const type of ["pointerdown", "keydown"]) lifecycle.addEventListener(document, type, event => {
    if (!event.isTrusted || !(event.target instanceof HTMLElement) || event.target.id === "jt-apply-host") return;
    if (event.target.closest("input, textarea, select, label, button, [role]")) sawHumanGesture = true;
    if (type !== "pointerdown" || !operation.active || !event.target.closest(TEXT_ENTRY)) return;
    const engaged = fieldsHolding(event.target);
    if (!engaged.length) return;
    for (const field of engaged) editedByPerson.add(field.key);
    operation.stop();
    drawReview();
  }, true);
  for (const type of ["beforeinput", "input", "change"]) lifecycle.addEventListener(document, type, protectManualEdit, true);

  // The controls on the page by id or name, and whether each is shown: it
  // changes when the form moves to its next page under the same url, by
  // drawing new controls (Workday) or by showing the next section of
  // controls it already holds (Breezy HR's Continue, 2026-12-06), not when
  // the person types. Recorded after a fill pass; a change with none of the
  // filled controls left on screen means a page the person moved to by
  // hand, and the panel offers Autofill for it.
  const pageSignature = () =>
    // The #jt-apply filter is belt and braces now rather than the mechanism: a
    // document query does not cross a shadow boundary, so the panel's own
    // switches and textarea are not in this list at all. It stays because it
    // costs nothing and tests/extension/panel.test.cjs encodes the bug it was
    // written for - opening the report box counted as the page changing and
    // reset the flow - and that guarantee should not come to depend on one
    // subtle fact about where the panel is mounted.
    [...document.querySelectorAll("input, textarea, select")].filter((e) => !e.closest("#jt-apply")).map((e) => (e.id || e.name || e.type) + (e.getClientRects().length ? "" : ":hidden")).join("|");
  let filledPageSignature = null;
  const clickLikeAPerson = (el) => {
    for (const t of ["mousedown", "mouseup"]) el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true }));
    el.click();
  };
  // The panel appears when a form is on the page and goes when it is not,
  // so the posting page shows nothing and the form page shows the button
  // without a reload.
  function mount() {
    if (submission) return;
    if (operation.busy) {
      if (location.href !== mountedFor) operation.stop();
      surface.ensure();
      return;
    }
    const here = location.href;
    if (reader.ready()) {
      // A page that hydrates after load (Greenhouse's board is a Remix app)
      // can throw the panel out of the body with the rest of the markup it
      // did not render; put it back rather than believing it is there.
      surface.ensure();
      if (mountedFor === here && panelUp && fill && filledPageSignature && pageSignature() !== filledPageSignature) {
        // A control coming or going beside the filled ones is the same page:
        // a required react-select drops its hidden input once the person
        // answers it (Greenhouse's location). Treating that as a new page
        // dropped the fill, and the Submit that followed recorded an empty one.
        if (fields.some(isOnScreen)) {
          filledPageSignature = pageSignature();
          return;
        }
        filledPageSignature = null;
        step += 1;
        fields = [];
        fill = null;
        filled = new Map();
        showAutofillOffer("The form moved to a new page.");
        return;
      }
      if (mountedFor === here && panelUp) return;
      mountedFor = here;
      applicationContext.reset();
      fields = [];
      fill = null;
      filled = new Map();
      panelUp = true;
      showAutofillOffer();
    } else if (!fill && reader.applyButton && reader.applyButton()) {
      // The posting page, with the button that opens the form on it (the
      // selector table clicks it on 25 ATSs). Offered, never pressed unasked;
      // once the form appears the tick above takes over.
      if (mountedFor === here + "#open" && panelUp) return;
      mountedFor = here + "#open";
      panelUp = true;
      render(`
        <p>This is the posting. The application form is a click away.</p>
        <button id="jt-open" class="primary">Open the application</button>
      `);
      on("click", "jt-open", () => {
        const btn = reader.applyButton();
        if (btn) clickLikeAPerson(btn);
        mountedFor = null;
      });
    } else if (panelUp && !fill) {
      // No form and nothing recorded on it: the posting page, or a page
      // away from the form. A panel after a submit stays for its message.
      surface.remove();
      panelUp = false;
      mountedFor = null;
    }
  }

  const openedFrom = createOpenedFrom();
  const applicationContext = createApplicationContext(api, lifecycle, () => { if (visibleView === "offer") showAutofillOffer(offerNotice); }, openedFrom);

  // Which view is painted, so a late answer cannot paint over a newer one.
  let visibleView = null;
  let offerNotice = undefined;
  function showAutofillOffer(lead) {
    offerNotice = lead;
    visibleView = "offer";
    render(`
      ${lead ? `<p class="notice" role="status">${escapeHtml(lead)}</p>` : ""}
      <button id="jt-autofill" class="primary">Autofill this page <span aria-hidden="true">↗</span></button>
      ${applicationContext.sources()}
    `);
    on("click", "jt-autofill", runAutofill);
    applicationContext.load();
  }

  // A reader's trace of a fill, kept by key: the fields are read again
  // after a fill pass (revealed fields), and a fresh field object has no
  // trace, which left report 10 blank where report 8 had them.
  const fillTraces = new Map();
  async function fillEntry(entry, value, file, explicit = false) {
    const field = fieldByKey(entry.key);
    if (!field) return false;
    const current = reader.current(field);
    const previous = filled.get(entry.key);
    if (!explicit && previous?.error && current === previous.value) return false;
    // Entries the page added since it was read are its reading of the
    // resume the fill gave it (Breezy HR opens one editor per role it read,
    // 2026-12-06), not the person's: the group's first fill still adds the
    // rows it missed and fills the boxes it left blank. The reader keeps
    // every entry and value already there.
    const pageAdded = field.kind === "group" && !previous;
    if (!explicit && (editedByPerson.has(entry.key) || previous?.kept || (current && !pageAdded && current !== previous?.value))) {
      filled.set(entry.key, { ok: !!current, value: current, kept: true });
      return false;
    }
    let ok = false;
    let error = null;
    try {
      ok = await reader.fill(field, value, file);
    } catch (e) {
      if (isStopped(e)) throw e;
      lastError = String(e);
      error = String(e.message || e);
      fillTraces.set(entry.key, [...(field._trace || []), `threw: ${String(e)}`]);
    }
    if (field._trace && field._trace.length) fillTraces.set(entry.key, field._trace);
    filled.set(entry.key, { ok, value: file ? file.name : value, ...(error ? { error } : {}) });
    // What the control shows for the answer: one place of "Jersey City, NJ,
    // United States | Jersey City | NJ", the option a list took. The submit
    // compares against it, so the fill's own choice is never banked as one
    // the person typed.
    if (ok && !file) entry.shown = reader.current(field);
    return ok;
  }

  function runAutofill() {
    return runOperation(runPage);
  }

  // Waits for the site's saves of everything written so far (a reader whose
  // site confirms saves, reader.settle) and marks each field it did not
  // confirm, the way a fill that threw is marked.
  async function settleSaves() {
    if (!reader.settle) return;
    for (const { key, error } of await reader.settle()) {
      lastError = error;
      filled.set(key, { ok: false, value: filled.get(key)?.value ?? null, error });
      fillTraces.set(key, [...(fillTraces.get(key) || []), `unconfirmed: ${error}`]);
    }
  }
  // A fill the person asked for in the review is done once the site saved it.
  async function fillAndSettle(entry, value, file, explicit) {
    const ok = await fillEntry(entry, value, file, explicit);
    await settleSaves();
    return ok && !filled.get(entry.key)?.error;
  }

  // DOM quiet is only a rendering heuristic, not a server-save receipt.
  const formFingerprint = () =>
    [...document.querySelectorAll("input, textarea, select, button[aria-pressed]")]
      .map((e) => (e.value || "") + (e.getAttribute("aria-pressed") || ""))
      .join("") + document.querySelectorAll("*").length;
  async function waitForQuietForm(checks = QUIET_AFTER_UPLOAD) {
    let last = formFingerprint();
    let quiet = 0;
    for (let waited = 0; waited < QUIET_MAX_MS && quiet < checks; waited += QUIET_CHECK_MS) {
      await sleep(QUIET_CHECK_MS);
      const now = formFingerprint();
      quiet = now === last ? quiet + 1 : 0;
      last = now;
    }
  }
  // The site's saves settled, then the render they cause: the page as it
  // now stands.
  async function settleForm() {
    await settleSaves();
    await waitForQuietForm(QUIET_AFTER_SAVES);
  }

  // What the page holds after everything: a field the page reset is filled
  // once more, from fresh element references.
  // A form reveals fields as it is filled: Greenhouse's EEO block shows the
  // race question once Hispanic/Latino is answered (Bloomreach, 2026-09-08).
  // After a fill pass the form is read again; what appeared is resolved onto
  // the same ledger row and filled.
  async function fillRevealedFields(file) {
    for (let round = 0; round < REVEAL_ROUNDS; round++) {
      await settleForm();
      await readFields();
      const fresh = fields.filter((f) => !entryByKey(f.key));
      if (!fresh.length) return;
      const res = await apiInOperation("user/apply/resolve", "POST", {
        url: location.href,
        opened_from: openedFrom(),
        fields: fresh.map(apiField),
        step: step,
        fill_id: fill.fill_id,
      });
      if (!res.ok) return;
      for (const entry of res.json.fields) {
        if (fieldByKey(entry.key)?._person) entry.never_ai = true;
        fill.fields.push(entry);
        if (entry.rung === "resume") await fillEntry(entry, null, file);
        else if (entry.value != null) await fillEntry(entry, entry.value, null);
      }
    }
  }

  const isFilled = (entry) => {
    const f = filled.get(entry.key);
    return !!(f && f.ok && f.value != null && f.value !== "");
  };
  async function refillLostValues() {
    await settleForm();
    const lost = fill.fields.filter((e) => {
      const field = fieldByKey(e.key);
      return field && e.value != null && e.rung !== "resume" && isFilled(e) && !reader.current(field);
    });
    if (!lost.length) return;
    await readFields();
    for (const entry of lost) await fillEntry(entry, entry.value, null);
    await settleSaves();
  }

  // One call for what the rules left blank, sent as soon as the API has
  // resolved the page (page-fill.js), so the model drafts while the rest is
  // filled. Null when there is nothing to ask.
  function askModel(entries) {
    if (!entries.length) return null;
    return {
      count: entries.length,
      reply: api("user/apply/suggest", "POST", {
        job_id: fill.job_id,
        fill_id: fill.fill_id,
        fields: entries.map((e) => ({ key: e.key, label: e.label || e.key, kind: e.kind, options: e.options, hint: e.hint })),
      }),
    };
  }
  // Once the rest is filled: the answers land in the form like any other
  // rung, marked "ai" so the panel and the ledger say so.
  async function applyModelAnswers(asked) {
    if (!asked) return;
    render(workingStatus("Preparing answers", `Working through ${asked.count} unanswered form item${asked.count === 1 ? "" : "s"}…`));
    const res = await operation.wait(asked.reply);
    if (!res.ok) {
      lastError = res;
      fill.ai_error = res.stale ? "extension updated, reload this page" : res.json?.detail?.code || res.status;
      return;
    }
    for (const key of res.json.skipped || []) {
      const entry = entryByKey(key);
      if (entry) entry.never_ai = true;
    }
    for (const [key, answer] of Object.entries(res.json.answers || {})) {
      const entry = entryByKey(key);
      if (!entry) continue;
      if (await fillEntry(entry, answer, null)) {
        entry.rung = "ai";
        entry.value = answer;
      }
    }
  }

  async function trackFilledJob() {
    const current = fill;
    const result = await api(`user/apply/fills/${current.fill_id}/track`, "POST", {});
    if (fill !== current) return;
    if (result.ok) {
      fill.job_id = result.json.job_id;
      fill.board_saved = true;
      fill.board_error = false;
      applicationContext.markIdle();
      await applicationContext.load();
    } else fill.board_error = true;
  }

  const { showFillResult, drawReview, reviewAction } = createApplicationReview({
    state: {
      get fill() { return fill; },
      get filled() { return filled; },
      get reviewState() { return reviewState; }, set reviewState(value) { reviewState = value; },
      get reviewMessage() { return reviewMessage; }, set reviewMessage(value) { reviewMessage = value; },
      get panelUp() { return panelUp; },
      editedByPerson,
    },
    render, on, api, surface, operation, fieldByKey, reader, fieldContainer, featureAllowed,
    isModelAnswerable, entryByKey, runOperation, apiInOperation, fillEntry: fillAndSettle, trackFilledJob, runAutofill,
  });

  const { queueReport, autoReport } = createApplicationReportCapture({
    reader, fieldContainer, apiField, fillTraces, send, VERSION, BUILD,
    getFields: () => fields, getFill: () => fill, getReviewState: () => reviewState, getFilled: () => filled,
    getLastError: () => lastError, getPolicy: () => policy, getTableRevision: () => tableRevision, getTiming: () => timing.phases,
  });

  const reportPanel = createReportPanel({ on, surface, reader, readFields, getFields: () => fields, queueReport });

  const runPage = createPageFill({
    openedFrom,
    state: {
      get visibleView() { return visibleView; }, set visibleView(value) { visibleView = value; },
      get policy() { return policy; }, set policy(value) { policy = value; },
      get tableRevision() { return tableRevision; }, set tableRevision(value) { tableRevision = value; },
      get fields() { return fields; }, set fields(value) { fields = value; },
      get step() { return step; }, set step(value) { step = value; },
      get fill() { return fill; }, set fill(value) { fill = value; },
      get lastError() { return lastError; }, set lastError(value) { lastError = value; },
      get filled() { return filled; }, set filled(value) { filled = value; },
      get reviewState() { return reviewState; }, set reviewState(value) { reviewState = value; },
      get reviewMessage() { return reviewMessage; }, set reviewMessage(value) { reviewMessage = value; },
      get filledPageSignature() { return filledPageSignature; }, set filledPageSignature(value) { filledPageSignature = value; },
    },
    render, operation, send, reader, featureAllowed, readFields, apiInOperation, apiField,
    on, runAutofill, fieldByKey, adapterContext, fetchPdf, fillEntry, waitForQuietForm, fillRevealedFields, isFilled,
    isModelAnswerable, askModel, applyModelAnswers, refillLostValues, settleForm, settleSaves, trackFilledJob, showFillResult, autoReport, pageSignature,
    prefs, formFingerprint, clickLikeAPerson, sleep, timing,
    knownResume: () => applicationContext.current?.resume || null,
  });

  const submissionTracker = createSubmissionTracker({
    on, reader, surface, lifecycle, send, render, mount, fieldByKey, openedFrom,
    getFill: () => fill, getSubmission: () => submission,
    setSubmission: (value) => { submission = value; },
    setVisibleView: (value) => { visibleView = value; },
    setPanelUp: (value) => { panelUp = value; },
    setMountedFor: (value) => { mountedFor = value; },
  });
  submissionTracker.start();

  // The popup and the keyboard commands, relayed by the background worker.
  // Only a frame with a reader gets here, so the frame that holds the form
  // is the one that answers; an embedded form's frame answers for the page.
  const tabStatus = () => ({
    ok: true,
    host: location.hostname,
    adapter: reader.host || null,
    form: !!adapter && reader.ready(),
    busy: operation.busy,
    filled: !!fill,
    submission: submission?.status || null,
    title: applicationContext.matchedTitle() || submission?.title || document.title,
    onBoard: applicationContext.current ? !!applicationContext.current.job : null,
  });
  const tabMessage = (msg, _sender, reply) => {
    if (!msg || msg.kind !== "tab") return;
    if (msg.action === "autofill") {
      const can = !submission && !operation.busy && panelUp && !!adapter && reader.ready();
      if (can) {
        if (prefs.collapsed) toggleCollapsed();
        runAutofill();
      }
      reply({ ...tabStatus(), started: can });
    } else if (msg.action === "show") {
      if (panelUp && prefs.collapsed) toggleCollapsed();
      reply({ ...tabStatus(), shown: panelUp });
    } else reply(tabStatus());
  };
  chrome.runtime.onMessage.addListener(tabMessage);
  lifecycle.onInvalidated?.(() => chrome.runtime.onMessage.removeListener(tabMessage));
}
