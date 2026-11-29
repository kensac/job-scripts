import { setNative } from "../adapters/dom";
import { escapeHtml } from "./panel-markup.js";

// The account a hiring site asks for before its application: a Workday
// tenant's sign-up and sign-in, iCIMS's log-in, Oracle's email and PIN.
//
// The person (or whoever drives the browser for them) presses one panel
// button per site. The worker's API makes the address and password
// (api.apply.accounts), this module types them into the site's own form and
// presses the site's own button, and a code the site emails is read from the
// person's mailbox by the API and typed in the same way. The password and
// the code are never painted in the panel, never logged, and never captured
// into a page report (report-capture.js redacts them).

const TEXT_TYPES = new Set(["", "text", "email", "tel", "password", "number"]);
const isVisible = (el) => el.getClientRects().length > 0 && !el.disabled && el.type !== "hidden";
const textLike = (el) => TEXT_TYPES.has(el.type);

function describe(el) {
  const labels = el.labels ? [...el.labels].map((l) => l.textContent) : [];
  return [el.name, el.id, el.autocomplete, el.placeholder, el.getAttribute("aria-label"), el.getAttribute("data-automation-id"), ...labels]
    .filter(Boolean).join(" ");
}

const EMAIL = /e-?mail|user ?name|login id/i;
const CODE = /verification code|one[- ]time|passcode|security code|\bpin\b|\bcode\b/i;
const NOT_CODE = /zip|postal|area|country|promo|referral|coupon/i;
const SENDS_CODE = /(send|sent|email) (you )?(a |an |the )?(verification code|one[- ]time|pin|passcode|code)/i;
const AGREE = /agree|terms|privacy|consent|acknowledge/i;

// The site's own button for a step, by what it says.
const BUTTON_WORDS = {
  "sign-up": /create (an )?account|sign up|register/i,
  "sign-in": /sign in|log ?in|continue/i,
  email: /next|continue|send|sign in|submit/i,
  code: /verify|submit|continue|next|confirm/i,
};

function scopeOf(nodes) {
  const form = nodes[0].closest("form");
  if (form && nodes.every((n) => form.contains(n))) return form;
  const body = nodes[0].ownerDocument.body;
  let root = nodes[0].parentElement || body;
  while (root !== body && !nodes.every((n) => root.contains(n))) root = root.parentElement;
  // Widen to the nearest ancestor that also holds a button, since a
  // single-page site often renders its button beside the fields' box.
  while (root !== body && !root.querySelector("button, [role=button], input[type=submit]")) root = root.parentElement;
  return root;
}

function buttonIn(scope, kind) {
  const words = BUTTON_WORDS[kind];
  const buttons = [...scope.querySelectorAll("button, [role=button], input[type=submit]")].filter(isVisible);
  const text = (b) => (b.value && b.tagName === "INPUT" ? b.value : b.textContent || b.getAttribute("aria-label") || "").trim();
  return buttons.find((b) => words.test(text(b))) || (kind !== "sign-up" ? buttons.find((b) => b.type === "submit") : null) || null;
}

/** The account step on the page, or null: its kind and its controls. */
export function findAccountStep(doc = document) {
  const inputs = [...doc.querySelectorAll("input")].filter(isVisible);
  const texts = inputs.filter(textLike);
  const passwords = texts.filter((i) => i.type === "password");
  const email = texts.find((i) => i.type === "email" || (i.type !== "password" && EMAIL.test(describe(i))));
  const code = texts.find((i) => i.type !== "password" && i !== email && (i.autocomplete === "one-time-code" || (CODE.test(describe(i)) && !NOT_CODE.test(describe(i)))));
  const make = (kind, controls) => {
    const scope = scopeOf(controls);
    return { kind, scope, email: email || null, passwords, code: code || null, button: buttonIn(scope, kind) };
  };
  // Small forms only: an application page has many fields and is never one
  // of these, even when it asks for an email or a zip code.
  if (code && !passwords.length && texts.length <= 3) return make("code", [code]);
  if (email && passwords.length >= 2 && texts.length <= 6) return make("sign-up", [email, ...passwords]);
  if (email && passwords.length === 1 && texts.length <= 4) {
    const scope = scopeOf([email, passwords[0]]);
    return make(buttonIn(scope, "sign-up") && !buttonIn(scope, "sign-in") ? "sign-up" : "sign-in", [email, passwords[0]]);
  }
  if (email && !passwords.length && texts.length <= 2 && SENDS_CODE.test(doc.body.innerText)) return make("email", [email]);
  return null;
}

// A tenant's first host label, as the API names the alias, for the panel's
// words when the board does not know the company.
const siteName = (host) => {
  const label = host.split(".")[0].replace(/^(careers|jobs|career|job)-(?=.)/, "");
  return label.charAt(0).toUpperCase() + label.slice(1);
};

// How often the API is asked for the verification email while the panel
// waits: Gmail search costs 5 quota units, a few hundred a minute is the
// per-user cap, so every 5 s is far inside it and a code is typed within
// seconds of its arrival.
const POLL_MS = 5000;
// A verification email arrives within seconds when it arrives at all. After
// this long the panel stops asking and offers Check again.
const WAIT_MS = 15 * 60 * 1000;
// How long a pressed button has to change the page before the step is read
// as refused; the sites measured answer in under a second.
const SETTLE_MS = 15000;
// How long the panel keeps saying how a site's account step ended: long
// enough to read it on the application that follows, not on every later visit.
const STATUS_MS = 60 * 60 * 1000;

// Plain timers, not the fill operation's sleep: an account step is not an
// Autofill and has no operation to pause or stop.
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export function createAccountStep({ api, render, on, clickLikeAPerson, lifecycle, getCompany, atsName }) {
  const host = location.hostname;
  const key = `jt-account:${host}`;
  let state = null;
  let repaint = () => {};
  let shown = null;
  let busy = false;
  let polling = 0;
  let waiting = false;

  const load = async () => {
    try {
      state = (await chrome.storage.local.get(key))[key] || null;
    } catch (_) {
      state = null;
    }
  };
  const save = async (next) => {
    state = { ...(state || {}), ...next, host, at: Date.now() };
    try { await chrome.storage.local.set({ [key]: state }); } catch (_) { /* the panel still shows it */ }
    repaint();
  };

  const company = () => getCompany() || siteName(host);

  // What the panel says about this site's account, in one line.
  function statusLine() {
    if (!state?.status || Date.now() - (state.at || 0) > STATUS_MS) return "";
    const who = state.email ? ` as ${escapeHtml(state.email)}` : "";
    const line = {
      created: `Account created for ${escapeHtml(company())}${who}. Saved in Job Tracker.`,
      "signed-in": `Signed in to ${escapeHtml(company())}${who}.`,
      waiting: `Verification email sent${state.email ? ` to ${escapeHtml(state.email)}` : ""}; waiting for it to arrive.`,
      "code-entered": "Verification code entered.",
      failed: `Could not finish: ${escapeHtml(state.reason || "the site did not accept it")}.`,
    }[state.status];
    const tone = state.status === "failed" ? "notice" : state.status === "waiting" ? "notice info" : "notice good";
    return line ? `<p class="${tone} account-status" role="status" aria-label="Account status">${line}</p>` : "";
  }

  function paint(step) {
    shown = step.kind;
    const name = escapeHtml(company());
    const action = {
      "sign-up": { label: `Create account for ${name}`, lead: `${name} asks for an applicant account before the application. Job Tracker makes one with a generated password, keeps it encrypted for you, and signs in with it next time.` },
      "sign-in": { label: `Sign in to ${name}`, lead: `Sign in with the account Job Tracker keeps for ${name}.` },
      email: { label: `Continue as your Job Tracker address`, lead: `${name} signs you in with a code sent to your email. Job Tracker types the address and then the code.` },
      code: { label: `Enter the code from your email`, lead: `Job Tracker reads the code ${name} emailed and types it in.` },
    }[step.kind];
    render(`
      <div class="result-heading"><span class="eyebrow">Account step</span><h4>${step.kind === "code" ? "Verify your email" : step.kind === "sign-up" ? "Create an account" : "Sign in"}</h4><p>${action.lead}</p></div>
      ${statusLine()}
      <button id="jt-account-go" class="primary" ${busy || waiting ? "disabled" : ""}>${busy || waiting ? (state?.status === "waiting" ? "Waiting for the email…" : "Working…") : action.label}</button>
      <details class="help"><summary>Where the password lives</summary><p>Generated for this site alone and stored encrypted in Job Tracker. It is typed into the site's own form and never shown here. You can see or delete it under <a href="https://www.kanishksachdev.com/job-tracker/apply?tab=accounts" target="_blank" rel="noopener noreferrer">Applicant accounts</a> in Job Tracker.</p></details>
    `);
    on("click", "jt-account-go", () => act());
  }

  async function credentials(kind) {
    if (kind === "sign-in") {
      const res = await api(`user/apply/accounts/credentials?url=${encodeURIComponent(location.href)}`, "GET");
      if (!res.ok && res.json?.detail?.code === "NO_ACCOUNT") return { error: "Job Tracker has no account for this site. Use the site's create-account link, then choose Create account." };
      return res.ok ? { json: res.json } : { error: res.signin ? "your Job Tracker session has ended; sign in to Job Tracker" : "Job Tracker could not read the account" };
    }
    const res = await api("user/apply/accounts", "POST", { url: location.href, ats: atsName(), company: getCompany() || null });
    if (res.ok) return { json: res.json };
    const code = res.json?.detail?.code;
    return { error: code === "NO_ACCOUNT_EMAIL" ? "set an email or an account email domain on your Job Tracker profile" : res.signin ? "your Job Tracker session has ended; sign in to Job Tracker" : "Job Tracker could not make the account" };
  }

  // Types the account into the step and presses the site's button, then
  // reads what the site did: the step gone is success, a code step is a
  // verification to wait for, the same step with an error is a refusal.
  async function act() {
    const step = findAccountStep();
    if (!step || busy) return;
    busy = true;
    try {
      if (step.kind === "code") return await waitForCode();
      const got = await credentials(step.kind === "email" ? "sign-up" : step.kind);
      if (got.error) return await fail(got.error);
      const { account, password } = got.json;
      await save({ accountId: account.id, email: account.email, kind: step.kind });
      setNative(step.email, account.email);
      if (step.kind !== "email") for (const box of step.passwords) setNative(box, password);
      if (step.kind === "sign-up") {
        for (const box of step.scope.querySelectorAll("input[type=checkbox]")) {
          const label = describe(box) + " " + (box.closest("label")?.textContent || "");
          if (!box.checked && isVisible(box) && AGREE.test(label)) clickLikeAPerson(box);
        }
      }
      const button = step.button || buttonIn(step.scope, step.kind);
      if (!button) return await fail("the site's button was not found; press it on the form");
      const pressedAt = new Date().toISOString();
      await save({ pressedAt, status: null, reason: null });
      clickLikeAPerson(button);
      await settle(step, account.id);
    } finally {
      busy = false;
      shown = null;
      repaint();
    }
  }

  async function settle(step, accountId) {
    const started = Date.now();
    while (Date.now() - started < SETTLE_MS) {
      await pause(400);
      const now = findAccountStep();
      if (now?.kind === "code" && step.kind !== "code") {
        await save({ status: "waiting" });
        return waitForCode();
      }
      if (!now || now.kind !== step.kind) {
        // A code step finishes whatever started it: a sign-up's code makes
        // the account, a sign-in's code signs in.
        const finished = step.kind === "code" ? state?.kind : step.kind;
        if (finished === "sign-up") await api(`user/apply/accounts/${accountId}/signed-up`, "POST", {});
        else await api(`user/apply/accounts/${accountId}/signed-in`, "POST", {});
        await save({ status: finished === "sign-up" ? "created" : "signed-in" });
        return;
      }
    }
    const error = [...step.scope.querySelectorAll("[role=alert], [aria-live], .error, [class*=error], [data-automation-id*=rror]")]
      .filter(isVisible).map((e) => e.textContent.trim()).find(Boolean);
    await fail(error ? `the site said "${error.slice(0, 200).replace(/[.\s]+$/, "")}"` : "the site did not move past this step");
  }

  async function fail(reason) {
    await save({ status: "failed", reason });
    shown = null;
  }

  async function accountForCode() {
    if (state?.accountId) return state.accountId;
    const res = await api(`user/apply/accounts/credentials?url=${encodeURIComponent(location.href)}`, "GET");
    if (!res.ok) return null;
    await save({ accountId: res.json.account.id, email: res.json.account.email });
    return res.json.account.id;
  }

  // Asks the API for the verification email until it has come or WAIT_MS
  // has passed, then types the code and presses the site's button, or opens
  // the link on the site's own host.
  async function waitForCode() {
    waiting = true;
    try {
      return await pollForCode();
    } finally {
      waiting = false;
      repaint();
    }
  }

  async function pollForCode() {
    const run = ++polling;
    const accountId = await accountForCode();
    if (!accountId) return fail("Job Tracker has no account for this site, so it cannot tell which email to read; enter the code from your email");
    const since = state.pressedAt || new Date(Date.now() - WAIT_MS).toISOString();
    await save({ status: "waiting" });
    const started = Date.now();
    while (run === polling && !lifecycle.isInvalid && Date.now() - started < WAIT_MS) {
      const res = await api(`user/apply/accounts/${accountId}/verification?since=${encodeURIComponent(since)}`, "GET");
      const found = res.ok ? res.json : null;
      if (found?.status === "found") {
        const step = findAccountStep();
        if (found.code && step?.kind === "code") {
          setNative(step.code, found.code);
          const button = step.button || buttonIn(step.scope, "code");
          await save({ status: "code-entered" });
          if (button) {
            clickLikeAPerson(button);
            await settle(step, accountId);
          }
          return;
        }
        if (found.link && new URL(found.link).hostname === host) {
          await save({ status: "code-entered" });
          location.assign(found.link);
          return;
        }
      }
      // An unreadable mailbox is still a wait: the person may connect Gmail,
      // or type the code; the status says the email was sent either way.
      if (found?.status === "unavailable") await save({ status: "waiting", reason: found.reason });
      await pause(POLL_MS);
    }
    if (run === polling) await fail("no verification email arrived; check your inbox, or press the button again to look again");
  }

  /** Called on every mount tick: true when this module owns the panel. */
  async function check(show) {
    const step = findAccountStep();
    if (!step) {
      // The step is gone: say once how it ended, beside whatever comes next.
      return false;
    }
    if (state === null) await load();
    // A status change repaints the step still on the page; once the step is
    // gone the next view says the status instead (statusLine).
    repaint = () => {
      const now = findAccountStep();
      if (now) { shown = now.kind; show(() => paint(now)); }
    };
    if (busy || shown === step.kind) return true;
    show(() => paint(step));
    if (step.kind === "code" && state?.pressedAt && !waiting && state.status !== "failed") void waitForCode();
    return true;
  }

  return { check, load, statusLine, refresh: () => repaint(), get busy() { return busy || waiting; } };
}
