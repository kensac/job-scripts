import { isStopped } from "../runtime/operation";
import { alternatives } from "./alternatives";
import { commitControl, until } from "./dom";
import { placeMatcher } from "./places";
import { selectAll } from "./select.js";
import { tableProblems } from "./table-format.js";
// The reader for a form table (adapters/tables/<system>.json, format in
// table-format.js). It finds the controls the table names, reads them as
// fields for the resolver, and fills each the way the control itself takes
// a value: a text box is typed into, a select chosen, a radio or checkbox
// checked, a file input given the file, a list that opens on click opened
// and its option clicked.

// How long a step waits for the page: a list to open, an add to show its
// editor, a save to close it. Past this the page did not do it.
const ENTRY_WAIT_MS = 5000;
const PICKER_WAIT_MS = 3000;
// How long a searching list's options hold still before one is clicked.
const SETTLE_MS = 400;
// The facts whose list is a place search, matched as places.
const PLACE_FACTS = new Set(["location", "city"]);
// Enter presses for a list that opens only from the keyboard: BambooHR's
// takes two on a freshly drawn page (2026-12-06).
const KEYBOARD_PRESSES = 2;
// How often, and how far apart, an option is brought under the pointer.
const PRESS_TRIES = 5;
const PRESS_RETRY_MS = 150;
// A page may read a file it took and fill the form from it (Dayforce reads
// a resume on its server, then draws an editor per role it found). The fill
// waits out what the table says the page shows meanwhile, no longer than
// BUSY_CAP_MS, then until the page has held still for QUIET_MS, no longer
// than QUIET_CAP_MS. Measured on Dayforce, 2026-12-05: its read of a
// resume took 2.7 s, and the last of what it drew from it came 1.2 s after
// its upload list stopped marking the file as uploading. QUIET_MS clears
// that pause; the caps are several times the times seen, so a page that
// never settles costs a bounded wait. Paylocity's read of a resume took
// about ten seconds, 2026-12-05.
const BUSY_CAP_MS = 45000;
const QUIET_MS = 1500;
const QUIET_CAP_MS = 8000;
const NO = /^(no|false|n|0)\b/i;
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export const clean = (s) => String(s ?? "").replace(/\s+/g, " ").trim();

/** A url glob: `*` is any run of characters, everything else is literal. */
export function globMatches(glob, url) {
  return new RegExp("^" + glob.split("*").map((s) => s.replace(/[.+?^${}()|[\]\\]/g, "\\$&")).join(".*") + "$").test(url);
}

const visible = (el) => !!el && (el.type === "file" || el.getClientRects().length > 0 || el.offsetParent !== null);
/** @type {(selector: string, root: ParentNode, anyVisibility?: boolean) => any} */
const selectFirst = (selector, root, anyVisibility = false) => selectAll(selector, root).find((el) => anyVisibility || visible(el)) || null;

/**
 * A profile date as people write it ("August 2022", "Aug 2022", "2022-08",
 * "2022-08-15", "08/2022", "2022"), as year, month and day, or null.
 */
export function parseDate(text) {
  const t = clean(text).toLowerCase();
  let m = /\b((?:19|20)\d{2})-(\d{1,2})(?:-(\d{1,2}))?\b/.exec(t);
  if (m) return { year: m[1], month: Number(m[2]), day: Number(m[3] || 1) };
  m = /\b(\d{1,2})\/(?:(\d{1,2})\/)?((?:19|20)\d{2})\b/.exec(t);
  if (m) return { year: m[3], month: Number(m[1]), day: Number(m[2] || 1) };
  const year = /\b((?:19|20)\d{2})\b/.exec(t)?.[1];
  if (!year) return null;
  const named = MONTHS.findIndex((name) => new RegExp(`\\b${name.slice(0, 3).toLowerCase()}`).test(t));
  return { year, month: named >= 0 ? named + 1 : 1, day: 1 };
}

/** A table's dates take a format of month, day and year tokens: "MM/YYYY", "MMMM YYYY". */
export function formatDate(format, text) {
  const d = parseDate(text);
  if (!d || d.month < 1 || d.month > 12) return null;
  const { year, month, day } = d;
  const tokens = { MMMM: MONTHS[month - 1], MMM: MONTHS[month - 1].slice(0, 3), MM: String(month).padStart(2, "0"), M: String(month), DD: String(day).padStart(2, "0"), D: String(day), YYYY: year, YY: year.slice(2) };
  return format.replace(/MMMM|MMM|MM|M|DD|D|YYYY|YY/g, (t) => tokens[t]);
}

/** What one profile row puts in an entry field, or null when it has nothing for it. */
export function rowValue(key, row, spec) {
  if (key === "current") return row.current ? "true" : null;
  if (key === "end" && row.current) return null;
  const raw = row[key];
  if (raw == null || raw === "") return null;
  const date = typeof spec === "object" ? spec.date : undefined;
  if ((key === "start" || key === "end") && date) return formatDate(date, raw);
  return String(raw);
}

// The words of a label, for matching an option the form spells its own way.
const words = (s) => clean(s).toLowerCase().replace(/[^a-z0-9 ]+/g, " ").split(" ").filter(Boolean);
/** Two spellings of one name: every word of the shorter is in the longer. */
const sameName = (a, b) => {
  const [short, long] = [words(a), words(b)].sort((x, y) => x.length - y.length);
  return short.length > 0 && short.every((w) => long.includes(w));
};
// An answer that declines to give one, however a form words it: "Decline to
// self-identify", "Decline to answer", "Prefer not to say", "I don't wish to
// answer", "I do not want to answer", "Choose not to disclose". Every
// declining wording is one answer, and no other answer is. A refusal counts
// only when what it refuses is answering: "No, I do not wish to relocate"
// answers the question. The server's api.apply.rules holds the same set, read
// on the same normalized text ("don't" is "don t" whatever the apostrophe).
const ANSWERING = "(answer|say|disclose|identify|self identify|specify|state|share|respond|provide|reveal)";
const DECLINES = new RegExp(
  String.raw`\bdeclin(e|ed|es|ing)\b` +
    String.raw`|\bnot to ${ANSWERING}\b` +
    String.raw`|\b(prefer|rather) not( to)?( ${ANSWERING}\b|$)` +
    String.raw`|\b(do not|don ?t|did not|didn ?t) (wish|want|care) to ${ANSWERING}\b`,
);
const declines = (t) => DECLINES.test(words(t).join(" "));
/**
 * The option whose text is the value; else the shortest that begins with the
 * value as a whole word ("Yes" takes "Yes, I am", never "Yesterday"); else
 * the shortest holding every word of the value. A value that declines takes
 * the option that declines, whatever its wording ("Decline to self-identify"
 * takes "Prefer not to say"), and never a substantive one; a substantive
 * value never takes one that declines ("No" never takes "No, I don't wish
 * to answer").
 */
export function matchOption(options, value, text, loose = true) {
  const want = clean(value).toLowerCase();
  if (!want) return null;
  const all = options.map((el) => [el, clean(text(el)).toLowerCase()]);
  const exact = all.find(([, t]) => t === want);
  if (exact) return exact[0];
  const shortest = (list) => list.sort((a, b) => a[1].length - b[1].length)[0]?.[0] ?? null;
  if (declines(want)) return shortest(all.filter(([, t]) => declines(t)));
  const named = all.filter(([, t]) => !declines(t));
  const prefixed = named.filter(([, t]) => t.startsWith(want) && !/[a-z0-9]/.test(t.charAt(want.length)));
  if (prefixed.length) return shortest(prefixed);
  if (!loose) return null;
  const need = words(value);
  return shortest(named.filter(([, t]) => need.length > 0 && need.every((w) => words(t).includes(w))));
}

// Where a node sits in the page, as the chain of shadow hosts above it down
// to the node itself: nodes in different shadow trees have no order of
// their own (compareDocumentPosition calls them disconnected).
function treePath(node) {
  const path = [];
  for (let n = node; n; ) {
    path.unshift(n);
    n = /** @type {any} */ (n.getRootNode()).host || null;
  }
  return path;
}
/** -1 when `x` comes before `y` in the page, 1 after; shadow roots read in place. */
export function pageOrder(x, y) {
  const a = treePath(x);
  const b = treePath(y);
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    if (a[i] !== b[i]) return a[i].compareDocumentPosition(b[i]) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
  }
  return a.length - b.length;
}

/**
 * @param {any} bundled the table built into the extension
 * @param {import("./types").AdapterContext} context
 * @returns {import("./types").Adapter | undefined}
 */
export function createTableAdapter(bundled, context) {
  // The table this reader runs from: the bundled one, until a fill pins the
  // one the API published for this system (useTable below). Every function
  // reads it when called, so a swap holds from the next read of the form.
  let table = bundled;
  const href = () => location.href;
  if (!table.pages.some((p) => globMatches(p, href()))) {
    const carried = (table.marks || []).some((group) => group.every((s) => selectAll(s).length > 0));
    if (!carried) return undefined;
  }
  if ((table.skip || []).some((p) => globMatches(p, href()))) return undefined;

  const { operation } = context;
  const sleep = (ms) => operation.sleep(ms);
  const root = () => (table.form ? selectFirst(table.form, document, true) : document);
  const textOf = (el) => clean(el?.innerText || el?.textContent || "");

  // ---- controls -------------------------------------------------------------
  // Composed, as a person's own events are: a control inside a shadow root
  // (SmartRecruiters' spl- components) is watched from its host.
  const events = { bubbles: true, cancelable: true, composed: true };
  function setValue(el, value) {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, value);
    else el.value = value;
  }
  // Typing starts with a key: a masked input (Workable's MM/YYYY dates,
  // 2026-12-05) ignores a value that arrives without a keydown before it.
  function keyIn(el, value) {
    const key = { ...events, key: value.slice(-1) || "Unidentified" };
    el.dispatchEvent(new FocusEvent("focus", events));
    el.dispatchEvent(new KeyboardEvent("keydown", key));
    setValue(el, value);
    el.dispatchEvent(new InputEvent("input", { ...events, inputType: "insertText", data: value }));
    el.dispatchEvent(new KeyboardEvent("keyup", key));
  }
  async function type(el, value) {
    if (!(el.tagName === "INPUT" || el.tagName === "TEXTAREA")) return false;
    keyIn(el, value);
    el.dispatchEvent(new Event("change", events));
    await commitControl(el, operation, events);
    return true;
  }
  // A fill never submits a form. A submit or image input submits the form
  // it sits in on a click whatever the page meant it for (TalNet's "Add
  // another" posts the half-filled application and reloads), so it is
  // left for the person, and the step it served goes no further.
  function click(el) {
    if (el.tagName === "INPUT" && (el.type === "submit" || el.type === "image") && el.form) return false;
    el.dispatchEvent(new MouseEvent("mousedown", events));
    el.dispatchEvent(new MouseEvent("mouseup", events));
    el.click();
    return true;
  }
  // A person's click lands on the innermost element under the pointer. A
  // web component may listen only there: SmartRecruiters' list option
  // picks on a click inside its shadow root and ignores one on itself
  // (its own click() method, which picks, is out of a content script's
  // reach), 2026-12-05. What lies over the option (the panel) is looked
  // through, as the option is what the person means.
  const within = (node, ancestor) => {
    for (let n = node; n; n = n.parentNode || /** @type {any} */ (n).host) if (n === ancestor) return true;
    return false;
  };
  // The innermost element under the pointer at the middle of `el`, or null
  // when something else is there, as when the page has scrolled it away.
  function pointedAt(el) {
    const box = el.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const related = (n) => within(n, el) || within(el, n);
    /** @type {any} */
    let hit = null;
    // Each step goes into the shadow root of what it hit, never back out
    // to a host above it (an option slotted into a list's host).
    for (let root = /** @type {any} */ (document), depth = 0; root && typeof root.elementsFromPoint === "function" && depth < 32; root = hit?.shadowRoot, depth++) {
      const next = root.elementsFromPoint(x, y).find((n) => n !== hit && related(n) && (!hit || within(n, hit)));
      if (!next) break;
      hit = next;
    }
    return hit && within(hit, el) ? hit : null;
  }
  // The options the table says mean no answer (JazzHR's "-- No answer --"
  // and the "No answer" or "Decline to answer" a list opens on, each with
  // a value of its own, 2026-12-05). One is never an answer the page holds,
  // and is chosen only when no other option names the value: a fill asked
  // to decline picks "Decline to answer", one asked for "No" never picks
  // "No answer". What a fill chose itself it reads back.
  const blank = (option) => !!table.blank && !!option?.matches(table.blank);
  const choseBlank = new WeakSet();
  const answers = (select) => [...select.options].filter((o) => o.value !== "" && !blank(o));
  function choose(select, value) {
    const pick = (options) => alternatives(value).map((want) => matchOption(options, want, (o) => o.text)).find(Boolean);
    const option = pick(answers(select)) || pick([...select.options].filter(blank));
    if (!option) return false;
    if (blank(option)) choseBlank.add(select);
    else choseBlank.delete(select);
    select.value = option.value;
    select.dispatchEvent(new Event("input", events));
    select.dispatchEvent(new Event("change", events));
    return true;
  }
  // A click is what a person does, and the page's own handler sees it. A
  // choice drawn as an element of its own (role="radio") says so in
  // aria-checked when it has no checked property.
  const isOn = (el) => (typeof el.checked === "boolean" ? el.checked : el.getAttribute("aria-checked") === "true");
  function check(input, on = true) {
    if (isOn(input) !== on) input.click();
    return isOn(input) === on;
  }
  // A drop zone may take the file and empty its input (SmartRecruiters
  // uploads it at once and lists it beside the input, 2026-12-05), so the
  // file given to an input is remembered as what it holds.
  const uploaded = new WeakMap();
  async function upload(input, file, busy, confirm) {
    if (!file) return false;
    const transfer = new DataTransfer();
    transfer.items.add(file);
    input.files = transfer.files;
    input.dispatchEvent(new Event("input", events));
    input.dispatchEvent(new Event("change", events));
    uploaded.set(input, file.name);
    // A page may hold the file until the person agrees to what it does
    // with it (Netflix asks "I Acknowledge" to its candidate privacy
    // statement before it reads a resume, 2026-12-06). The fill gives that
    // consent, as it ticks any other.
    if (confirm) {
      let button = null;
      await until(operation, () => !!(button = selectFirst(confirm, document)), ENTRY_WAIT_MS);
      if (!button) return false;
      click(button);
    }
    // Only where the table says the page works on the file: elsewhere a
    // page that never holds still (a chat widget) would hold every upload.
    if (busy) {
      await sleep(PRESS_RETRY_MS);
      await until(operation, () => !selectAll(busy).some(visible), BUSY_CAP_MS);
      await quiet();
    }
    return true;
  }
  // Until the page stops changing, so what a file starts (a resume read
  // into the form) is done before the fill goes on, and does not overwrite
  // or duplicate what the fill wrote.
  async function quiet() {
    if (typeof MutationObserver !== "function") return;
    let last = Date.now();
    const watch = new MutationObserver(() => (last = Date.now()));
    // Elements and text come and go; attributes alone (a spinner, a caret) are not work done.
    watch.observe(root() || document.documentElement, { subtree: true, childList: true, characterData: true });
    try {
      await until(operation, () => Date.now() - last >= QUIET_MS, QUIET_CAP_MS);
    } finally {
      watch.disconnect();
    }
  }
  const isPickerControl = (el) => el.getAttribute("role") === "combobox" || el.getAttribute("aria-haspopup") === "listbox";
  // A list that opens on click: open it, wait for its options, click the
  // one the value names. A list that searches as one types (`search`) is
  // given each spelling of the value in turn and offers what matches it.
  // With none named, the options on offer go back to the panel so the
  // model can choose among them.
  const optionLabel = (picker, o) => textOf((picker.label && selectFirst(picker.label, o, true)) || o);
  // The option a picker shows as picked, when its table says how to tell.
  // A list that marks its choice this way comes with one picked already,
  // the page's guess (SmartRecruiters presets the phone country from where
  // the visitor is, 2026-12-05): that is not the person's answer, so the
  // choice counts as a value only once a fill has made it.
  const pickedByFill = new WeakSet();
  // A picker button's text as the page first drew it.
  const drawn = new WeakMap();
  // A question's own options, when the table's option selector also finds
  // other questions' lists (SmartRecruiters keeps each list in its own
  // question's shadow tree); options elsewhere (a list drawn at the end of
  // the page) when it has none.
  const ownOptions = (field, options) => {
    const own = field._box ? options.filter((o) => within(o, field._box)) : [];
    return own.length ? own : options;
  };
  const chosenOption = (field) => {
    const picker = field._picker;
    return picker?.chosen ? ownOptions(field, selectAll(picker.option)).find((o) => selectAll(picker.chosen, o).length > 0) || null : null;
  };
  async function pick(field, el, value) {
    const picker = field._picker;
    const label = (o) => optionLabel(picker, o);
    // A list's options are the ones its opening drew. One opened just after
    // another list took a pick may still show that list's: Netflix's redraws
    // its options as new elements on the pick and closes about 50 ms later
    // (2026-12-06), so the disability list read the veteran list's "I choose
    // not to disclose", clicked it there, and stayed open and unanswered.
    // What was on screen before this list opened is not its own, unless it
    // is all still there a moment after: a list drawn in the page all along.
    const anyShown = () => ownOptions(field, selectAll(picker.option).filter(visible));
    const earlier = new Set(anyShown());
    const opened = Date.now();
    const shown = () => {
      const all = anyShown();
      const fresh = all.filter((o) => !earlier.has(o));
      const stayed = !fresh.length && earlier.size > 0 && Date.now() - opened >= SETTLE_MS && [...earlier].every((o) => o.isConnected && visible(o));
      return stayed ? all : fresh;
    };
    // A list that searches offers what starts with the typed text: an
    // option that only shares a word ("Albany, NY, US" for a typed "NY") is
    // another place, and so is one that holds every word after others
    // ("South Portland, Maine" for "Portland, Maine"). An option whose name
    // begins with the value's words, after a flag or a dialing code, is it
    // ("+1 United States of America" for "United States", Dayforce's
    // dialing codes).
    const leads = (o, want) => {
      const all = words(label(o));
      const named = all.filter((w, i) => all.slice(0, i + 1).some((x) => /[a-z]/.test(x)));
      const need = words(want);
      if (!need.every((w, i) => named[i] === w)) return false;
      // One word names an option only when it is the whole name after a
      // dialing code ("+91 India" for "India"), never a place it begins
      // ("Jersey City, NJ" for "Jersey").
      return need.length > 1 || (named.length === 1 && all.length > 1);
    };
    const named = (options, want) => matchOption(options, want, label, !picker.search) || (picker.search ? matchOption(options.filter((o) => leads(o, want)), want, label) : null);
    // A place search offers places of the same name in other states and
    // countries: the person's own is taken, wherever the list put it, and a
    // place in another region never is. A list that is not of places (a
    // country after its dialing code) is matched by name.
    const match = PLACE_FACTS.has(field.fact)
      ? (options, want) => {
          const place = placeMatcher(value, want, context.profile);
          return place.best(options, label) || named(options.filter((o) => !place.elsewhere(label(o))), want);
        }
      : named;
    // A searching list may still show what it offered for the text before,
    // and redraws as its search answers: an option clicked before then is
    // gone, and the pick with it (SmartRecruiters offers the typed text at
    // once and its suggestions after). Wait for an option the value names
    // among options that have held still for a moment; at the deadline,
    // take what is there.
    const offered = async (want) => {
      let before = "";
      let since = Date.now();
      await until(
        operation,
        () => {
          const options = shown();
          const now = options.map(label).join("\n");
          if (now !== before) {
            before = now;
            since = Date.now();
          }
          return options.length > 0 && (!want || (!!match(options, want) && Date.now() - since >= SETTLE_MS));
        },
        PICKER_WAIT_MS,
      );
      return shown();
    };
    const wants = alternatives(value);
    // In view, as for a person: a list opens beside its control, and only
    // an option on the screen is under a pointer.
    el.scrollIntoView?.({ block: "center", behavior: "instant" });
    // Already picked: opening the list again would leave it open, as a
    // click on the option already picked does not close it.
    const picked = chosenOption(field);
    if (picked && wants.some((want) => match([picked], want))) {
      pickedByFill.add(el);
      return true;
    }
    let options = [];
    if (!picker.search) {
      click(el);
      // A list the table says opens only from the keyboard (BambooHR's,
      // whose button takes no click but a person's, 2026-12-05) opens on
      // Enter, as for a person who tabbed to it. On a freshly drawn page
      // BambooHR's first Enter only readies the list and the second opens
      // it (measured 2026-12-06), so it is pressed again while nothing shows.
      for (let presses = 0; picker.keyboard && presses < KEYBOARD_PRESSES && !(await until(operation, () => shown().length > 0, SETTLE_MS)); presses++) {
        el.focus?.();
        el.dispatchEvent(new KeyboardEvent("keydown", { ...events, key: "Enter", code: "Enter", keyCode: 13, which: 13 }));
      }
      options = await offered();
    }
    for (const want of wants) {
      if (picker.search) {
        // Into the control first, as a person does: a list that searches
        // may offer what was typed into a closed control but take no pick
        // from it (Paylocity's state, 2026-12-05).
        el.focus?.();
        // Once: a list that toggles on a click would close for the next spelling.
        if (!shown().length) click(el);
        keyIn(el, want);
        options = await offered(want);
      }
      const option = match(options, want);
      if (option) {
        // The page may scroll while the list searches (SmartRecruiters
        // brings a new entry's editor into view, smoothly): the list
        // follows its control, so bring the control back, instantly, until
        // the option is under the pointer. A page with no layout (a test)
        // has nothing under any pointer: the option itself is clicked.
        let target = null;
        for (let tries = 0; !target && tries < PRESS_TRIES && typeof document.elementsFromPoint === "function"; tries++) {
          el.scrollIntoView?.({ block: "center", behavior: "instant" });
          option.scrollIntoView?.({ block: "nearest", behavior: "instant" });
          await sleep(PRESS_RETRY_MS);
          target = pointedAt(option);
        }
        click(target || option);
        await sleep(0);
        // The list closes on a pick it took. A blur before then reads the
        // typed text as unpicked and clears it (SmartRecruiters, 2026-12-05).
        const closed = await until(operation, () => !option.isConnected || !visible(option), PICKER_WAIT_MS);
        // An option never brought under the pointer was clicked on itself,
        // which a list that picks only on a click inside the option ignores:
        // if the list is still open, it did not take it.
        const laidOut = typeof document.elementsFromPoint === "function";
        if (!closed && laidOut && !target) break;
        pickedByFill.add(el);
        return true;
      }
    }
    field._seen = options.map(label).filter(Boolean).slice(0, 60);
    // With its legacy code too: a list may read only that (Dayforce's).
    el.dispatchEvent(new KeyboardEvent("keydown", { ...events, key: "Escape", code: "Escape", keyCode: 27, which: 27 }));
    // The last spelling typed is not an answer: left in the box, it would
    // read as one the person gave.
    if (picker.search) keyIn(el, "");
    // Until the list has gone: the next list opened would otherwise read
    // this one's options as its own while it closes (Netflix's lists,
    // 2026-12-06, each offered the veteran list's options after it). Gone
    // by what the list shows, not by the elements it showed: one may draw
    // its options again as it closes, and Netflix's was still open when the
    // fill went on.
    await until(operation, () => !shown().length, PICKER_WAIT_MS);
    return false;
  }

  // ---- reading ----------------------------------------------------------------
  function labelOf(el) {
    const ids = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean);
    const named = ids.map((id) => textOf(el.ownerDocument.getElementById(id))).filter(Boolean).join(" ");
    return clean(named || el.labels?.[0]?.innerText || el.closest("label")?.innerText || el.getAttribute("aria-label") || el.getAttribute("placeholder") || "");
  }
  const required = (el) => el.required || el.getAttribute("aria-required") === "true";
  function controlKind(el, fact) {
    if (fact === "resume" || el.type === "file") return "file";
    // One box to tick is a yes or no: ticked for yes, clear for no.
    if (el.type === "checkbox" || el.getAttribute("role") === "checkbox") return "yesno";
    if (el.tagName === "TEXTAREA") return "long";
    if (el.tagName === "SELECT" || isPickerControl(el)) return "select";
    return "text";
  }
  const entryLists = () => (table.entries || []).flatMap((e) => selectAll(e.list, root() || document));
  // A choice's words: the table's label for it, else its own aria-label,
  // its label attribute or <label>, else what its aria-labelledby names
  // (Rippling's role="radio" choices, which have no <label>; a radio's
  // aria-labelledby may name its question too), else its value.
  const labelledBy = (c) =>
    (c.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean).map((id) => textOf(c.ownerDocument.getElementById(id))).filter(Boolean).join(" ");
  const choiceText = (c, selector) =>
    clean((selector && textOf(selectFirst(selector, c.closest("label") || c.parentElement || c, true))) || c.getAttribute("aria-label") || c.getAttribute("label") || textOf(c.labels?.[0]) || labelledBy(c) || c.value);
  // An entry field's controls: one, or several that each take a part (a
  // month list and a year box).
  const fieldSpecs = (spec) => (Array.isArray(spec) ? spec : [spec]);
  const controlOf = (spec) => (typeof spec === "string" ? spec : spec.control);
  // What an entry field's control holds; else what the entry shows for it,
  // for a list that empties its box once it takes a pick (Waymo's school,
  // degree and discipline lists, 2026-12-06).
  const entryHolds = (entry, spec) => {
    const el = selectFirst(controlOf(spec), entry, true);
    const held = el && el.type !== "checkbox" ? el.value || "" : "";
    return held || (typeof spec === "object" && spec.shown ? textOf(selectFirst(spec.shown, entry, true)) : "");
  };

  function factFields(scope) {
    const out = [];
    const keys = new Set();
    for (const spec of table.facts) {
      // A fact with two controls (an email and its confirmation) keys the
      // second apart.
      const keyFor = () => {
        let key = `fact:${spec.fact}`;
        for (let n = 2; keys.has(key); n++) key = `fact:${spec.fact}:${n}`;
        keys.add(key);
        return key;
      };
      if (spec.choices) {
        const choices = selectAll(spec.choices, scope);
        if (!choices.length) continue;
        const listed = choices.map((c) => ({ el: c, text: choiceText(c, spec.choice_label) }));
        const kind = choices[0].type === "checkbox" && choices.length > 1 ? "multiselect" : "select";
        out.push({ key: keyFor(), label: spec.fact.replace(/_/g, " "), kind, required: choices.some(required), options: listed.map((c) => c.text), fact: spec.fact, _el: null, _choices: listed });
        continue;
      }
      const el = selectFirst(spec.control, scope, spec.fact === "resume");
      // A file the page took and lists in place of its input (BambooHR) is
      // still the fact's, read from where the page lists it.
      if (!el && spec.shown && textOf(selectFirst(spec.shown, document))) {
        out.push({ key: keyFor(), label: spec.fact === "resume" ? "Resume" : spec.fact.replace(/_/g, " "), kind: "file", required: false, options: [], fact: spec.fact, _el: null, _control: spec.control, _picker: null, _shown: spec.shown });
        continue;
      }
      if (!el) continue;
      const key = keyFor();
      const kind = spec.picker ? "select" : controlKind(el, spec.fact);
      // The resume's control is often a drop zone named by its prompt
      // ("Choose a file or drop it here", SmartRecruiters): the table says
      // what it takes, so the field says so too.
      const label = spec.fact === "resume" ? "Resume" : labelOf(el) || spec.fact.replace(/_/g, " ");
      if (spec.picker?.empty && !drawn.has(el)) drawn.set(el, textOf(el));
      out.push({ key, label, kind, required: required(el), options: el.tagName === "SELECT" ? [...el.options].map((o) => clean(o.text)).filter(Boolean) : [], fact: spec.fact, _el: el, _control: spec.control, _picker: spec.picker || null, _shown: spec.shown || null, _busy: spec.busy || null, _confirm: spec.confirm || null, _empty: spec.empty || null });
    }
    for (const spec of table.entries || []) {
      const add = selectFirst(spec.add, scope, true);
      if (!add && !selectAll(spec.list, scope).length) continue;
      out.push({ key: `fact:${spec.fact}`, label: spec.fact, kind: "group", required: false, options: [], fact: spec.fact, _entry: spec, _el: add });
    }
    return out;
  }

  // Whether an element is one a plain selector names (a box that marks
  // itself required, as a SmartRecruiters consent box does).
  const matches = (el, selector) => {
    if (selector.includes(">>>")) return false;
    try {
      return el.matches(selector);
    } catch {
      return false;
    }
  };
  function questionFields(scope, taken) {
    const out = [];
    const owned = entryLists();
    for (const spec of table.questions || []) {
      for (const box of selectAll(spec.box, scope)) {
        if (!visible(box) || owned.some((entry) => entry.contains(box))) continue;
        const el = spec.control ? selectFirst(spec.control, box, true) : null;
        const choices = spec.choices ? selectAll(spec.choices, box) : [];
        const anchor = el || choices[0];
        if (!anchor || taken.has(anchor)) continue;
        // Without the page's required mark when the label holds it
        // (BambooHR's " *"): the question is its words.
        const labelEl = selectFirst(spec.label, box, true);
        const mark = spec.required && labelEl ? selectFirst(spec.required, labelEl, true) : null;
        const whole = textOf(labelEl);
        const marked = textOf(mark);
        const label = clean(marked && whole.endsWith(marked) ? whole.slice(0, -marked.length) : whole);
        if (!label) continue;
        taken.add(anchor);
        let kind = el ? controlKind(el) : choices[0].type === "checkbox" && choices.length > 1 ? "multiselect" : "select";
        if (spec.picker && el) kind = "select";
        if (spec.picker?.empty && el && !drawn.has(el)) drawn.set(el, textOf(el));
        out.push({
          key: el?.name || el?.id || choices[0]?.name || `label:${label}`,
          label,
          kind,
          required: (el ? required(el) : choices.some(required)) || (!!spec.required && (matches(box, spec.required) || !!selectFirst(spec.required, box, true))),
          options: el?.tagName === "SELECT" ? answers(el).map((o) => clean(o.text)) : choices.map((c) => choiceText(c, spec.choice_label)),
          _el: el,
          _box: box,
          _choices: choices.map((c) => ({ el: c, text: choiceText(c, spec.choice_label) })),
          _picker: spec.picker && el ? spec.picker : null,
        });
      }
    }
    return out;
  }

  // The form is on the page when a fact's control or a question is: a
  // later page of the form may hold only questions.
  // A file input counts as shown wherever it is (pages hide it behind a
  // styled button), so it says the form is on screen only when the box
  // holding it is: Freshteam keeps its whole form, resume input included,
  // hidden until Apply Now (2026-12-06).
  const onScreen = (el) => !!el && (el.type !== "file" || visible(el.parentElement));
  const formShown = () => {
    const scope = root();
    return !!scope && (table.facts.some((f) => selectAll(f.control || f.choices, scope).some((el) => visible(el) && onScreen(el))) || (table.questions || []).some((q) => selectAll(q.box, scope).some(visible)));
  };
  async function openForm() {
    const opener = table.open ? selectFirst(table.open, document) : null;
    if (!opener || !click(opener)) return;
    await until(operation, formShown);
  }

  async function read() {
    await operation.checkpoint();
    if (!formShown()) await openForm();
    const scope = root();
    if (!scope) return [];
    const facts = factFields(scope);
    const fields = [...facts, ...questionFields(scope, new Set(facts.flatMap((f) => [f._el, ...(f._choices || []).map((c) => c.el)]).filter(Boolean)))];
    const at = (f) => f._el || f._box || f._choices?.[0]?.el;
    return fields.sort((a, b) => {
      const x = at(a);
      const y = at(b);
      return !x || !y || x === y ? 0 : pageOrder(x, y);
    });
  }

  // ---- filling ----------------------------------------------------------------
  async function put(field, el, value, file) {
    if (field.kind === "file" || el.type === "file") return await upload(el, file, field._busy, field._confirm);
    if (el.tagName === "SELECT") return choose(el, value);
    if (el.type === "checkbox" || el.type === "radio" || el.getAttribute("role") === "checkbox") {
      const on = !NO.test(clean(value));
      if (el.type) return check(el, on);
      if ((el.getAttribute("aria-checked") === "true") !== on) click(el);
      return true;
    }
    if (field._picker) return pick(field, el, value);
    // Prose keeps a "|" of its own; any other box takes the first alternative.
    const text = field.kind === "long" ? String(value ?? "") : (alternatives(value)[0] ?? "");
    // A number typed over the dialing code a phone box was drawn with is
    // read as one of its own (Recruitee's "+1" and "5550100199" made
    // "+55 501 001 99", Brazil, 2026-12-06): the code stays in front.
    const code = el.type === "tel" ? clean(el.value).match(/^\+\d{1,4}$/)?.[0] : null;
    return type(el, code && !text.startsWith("+") ? `${code} ${text}` : text);
  }

  async function fillChoices(field, value) {
    let took = false;
    for (const want of alternatives(value)) {
      const choice = matchOption(field._choices.map((c) => c.el), want, (el) => field._choices.find((c) => c.el === el).text);
      if (!choice) continue;
      took = check(choice) || took;
      if (choice.type === "radio" || choice.getAttribute("role") === "radio") break;
    }
    return took;
  }

  // One entry per profile row. A row the page already lists (its school or
  // company in a saved entry) is left as it is; each saved entry stands for
  // one row, as two roles may share an employer. Otherwise the row takes an
  // open editor not yet used, or the entry an add creates: the one that was
  // not there before, wherever the page puts it (Workable opens its editor
  // above the entries already saved). A control that already holds a value
  // keeps it.
  async function fillEntries(field) {
    const spec = field._entry;
    const controls = Object.values(spec.fields).flatMap(fieldSpecs).map(controlOf);
    const editable = (entry) => controls.some((c) => selectFirst(c, entry, true));
    // What one of an editor's boxes holds.
    const holding = (entry, key) => (spec.fields[key] ? clean(entryHolds(entry, fieldSpecs(spec.fields[key])[0])).toLowerCase() : "");
    const rows = (context.profile[spec.fact] || []).filter((row) => row && (row.school || row.company));
    const nameOf = (row) => clean(row.school || row.company).toLowerCase();
    const used = new Set();
    let wrote = false;
    for (const [i, row] of rows.entries()) {
      await operation.checkpoint();
      const scope = root() || document;
      const name = nameOf(row);
      const entries = selectAll(spec.list, scope);
      const saved = entries.filter((e) => !editable(e) && textOf(e).toLowerCase().includes(name));
      if (saved.length > rows.slice(0, i).filter((r) => nameOf(r).includes(name)).length) continue;
      // An open editor whose school or company is this row's is its own
      // (Dayforce opens one per role it read from the resume), the one
      // with this row's title too first, as one may work somewhere twice;
      // else one with no school or company yet (a preset date is not a
      // row); an editor holding another row is left as it is.
      const nameKey = row.school ? "school" : "company";
      const title = clean(row.title || "").toLowerCase();
      // A page's reading of a resume may spell a name its own way ("Google
      // LLC" for "Google"): the shorter name's words all in the longer's.
      const own = entries.filter((e) => !used.has(e) && editable(e) && sameName(holding(e, nameKey), name));
      let entry = own.find((e) => !title || sameName(holding(e, "title"), title)) || own[0] || entries.find((e) => !used.has(e) && editable(e) && !holding(e, nameKey));
      const added = !entry;
      if (!entry) {
        const before = new Set(entries);
        const add = selectFirst(spec.add, scope);
        if (!add || add.disabled || !click(add)) break;
        if (!(await until(operation, () => !!(entry = selectAll(spec.list, scope).find((e) => !before.has(e))), ENTRY_WAIT_MS))) break;
      }
      used.add(entry);
      for (const [key, specs] of Object.entries(spec.fields)) {
        for (const control of fieldSpecs(specs)) {
          const value = rowValue(key, row, control);
          if (value === null) continue;
          const el = selectFirst(controlOf(control), entry, true);
          if (!el || ((el.tagName === "INPUT" || el.tagName === "TEXTAREA") && el.type !== "checkbox" && entryHolds(entry, control))) continue;
          wrote = (await put({ kind: key === "description" ? "long" : "text", _picker: typeof control === "string" ? null : control.picker || null }, el, value, null)) || wrote;
        }
      }
      if (spec.save) {
        const save = selectFirst(spec.save, entry);
        if (save && click(save)) {
          // A save the page refused (a required control it would not take)
          // leaves its editor open for the person. Adding more would only
          // pile up editors; one the page opened itself does not stop the
          // rest (Dayforce asks why each past role ended, 2026-12-05).
          if (!(await until(operation, () => !save.isConnected || !visible(save), ENTRY_WAIT_MS)) && added) break;
        }
      }
    }
    return wrote;
  }

  // A field's control as it is now: a page may draw a control again (Dayforce
  // redraws the state list when the country is picked), and the one read
  // before is then detached.
  function live(field) {
    if (field._el?.isConnected || !field._control) return field._el;
    const again = selectFirst(field._control, root() || document, field.fact === "resume");
    if (again) field._el = again;
    return field._el;
  }
  async function fill(field, value, file) {
    await operation.checkpoint();
    try {
      if (field.kind === "group") return await fillEntries(field);
      if (field._choices?.length && !field._el) return await fillChoices(field, value);
      const el = live(field);
      if (!el || !el.isConnected) return false;
      return await put(field, el, value, file);
    } catch (e) {
      if (isStopped(e)) throw e;
      return false;
    }
  }

  function current(field) {
    if (field.kind === "group") {
      // An entry is saved, or an open editor that names its school or
      // company: Dayforce opens one per role it read from a resume, each
      // waiting on the person for a reason the role ended. A blank editor
      // is not an entry yet.
      const spec = field._entry;
      const controls = Object.values(spec.fields).flatMap(fieldSpecs).map(controlOf);
      const names = ["school", "company"].map((k) => spec.fields[k]).filter(Boolean).map((c) => fieldSpecs(c)[0]);
      const counted = (entry) => !controls.some((c) => selectFirst(c, entry, true)) || names.some((c) => clean(entryHolds(entry, c)));
      const n = selectAll(spec.list, root() || document).filter(counted).length;
      return n ? `${n} entries` : "";
    }
    if (field._choices?.length && !field._el) return field._choices.filter((c) => isOn(c.el)).map((c) => c.text).join(" | ");
    // Where the page lists what the control took, even once the control is
    // gone (BambooHR swaps its file input for the file's name, 2026-12-05).
    if (field._shown) {
      const shown = textOf(selectFirst(field._shown, document));
      if (shown) return shown;
    }
    const el = live(field);
    if (!el || !el.isConnected) return "";
    if (el.type === "file") return el.files?.[0]?.name || uploaded.get(el) || "";
    if (el.tagName === "SELECT") {
      const option = el.selectedOptions[0];
      return el.value && (!blank(option) || choseBlank.has(el)) ? clean(option?.text) : "";
    }
    if (el.type === "checkbox") return el.checked ? "Yes" : "";
    if (el.getAttribute("role") === "checkbox") return el.getAttribute("aria-checked") === "true" ? "Yes" : "";
    if (el.type === "radio") return el.checked ? labelOf(el) : "";
    if (field._picker?.chosen) {
      const picked = pickedByFill.has(el) && chosenOption(field);
      return picked ? optionLabel(field._picker, picked) : "";
    }
    // A picker opened from a button shows its choice as the button's text,
    // or its placeholder while nothing is picked: an element inside it, or
    // only the words (Comeet's lists read "Choose", 2026-12-06).
    const empty = field._picker?.empty;
    if (empty && (typeof empty === "string" ? selectFirst(empty, el, true) : textOf(el).toLowerCase() === clean(empty.text).toLowerCase())) return "";
    // A choice the page drew the button with (BambooHR presets Country) is
    // the page's, not the person's, until a fill or the person changes it.
    if (field._picker?.empty && !pickedByFill.has(el) && textOf(el) === drawn.get(el)) return "";
    if (el.tagName !== "INPUT" && el.tagName !== "TEXTAREA") {
      // A list showing no letter or digit shows no answer: Paylocity's
      // unanswered lists read "--" (2026-12-06).
      const text = textOf(el);
      return /[\p{L}\p{N}]/u.test(text) ? text : "";
    }
    // A box the page draws with words that are no answer (TriNet's salary
    // box opens on "$ 0", or "$ 0.00" when the pay is per hour, 2026-12-06).
    if (field._empty && [field._empty.text].flat().some((t) => clean(t).toLowerCase() === clean(el.value).toLowerCase())) return "";
    // A phone box the page draws with its dialing code already in it
    // holds no number yet (Recruitee's "+1", 2026-12-06).
    if (el.type === "tel" && /^\+\d{1,4}$/.test(el.value.trim())) return "";
    return el.value || "";
  }

  const button = (selector) => (selector ? selectFirst(selector, document) : null);
  const submitted = () => (table.done || []).some((d) => (typeof d === "string" ? selectAll(d).length > 0 : clean(document.body?.innerText || document.body?.textContent).includes(d.text)));
  const errors = () => selectAll('[aria-invalid="true"]', root() || document).map((el) => labelOf(el) || el.name || el.id);

  return {
    host: table.system,
    ready: () => formShown() || !!(table.open && selectFirst(table.open, document)),
    read,
    fill,
    current,
    submitButton: () => button(table.submit),
    nextButton: () => button(table.next),
    applyButton: () => button(table.open) || button(table.apply),
    submitted,
    errors,
    // A published table for THIS system replaces the one in use for the
    // fills that follow; any other, or one this build's reader cannot run,
    // is refused and the table in use stays. Returns whether it took.
    useTable(next) {
      if (!next || tableProblems(next).length || next.system !== bundled.system) return false;
      table = next;
      return true;
    },
  };
}
