import { isStopped } from "../runtime/operation";
import { alternatives } from "./alternatives";
import { commitControl, until } from "./dom";
import { selectAll } from "./select.js";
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
/**
 * The option whose text is the value; else the shortest that begins with the
 * value as a whole word ("Yes" takes "Yes, I am", never "Yesterday"); else
 * the shortest holding every word of the value.
 */
export function matchOption(options, value, text) {
  const want = clean(value).toLowerCase();
  if (!want) return null;
  const named = options.map((el) => [el, clean(text(el)).toLowerCase()]);
  const exact = named.find(([, t]) => t === want);
  if (exact) return exact[0];
  const shortest = (list) => list.sort((a, b) => a[1].length - b[1].length)[0]?.[0] ?? null;
  const prefixed = named.filter(([, t]) => t.startsWith(want) && !/[a-z0-9]/.test(t.charAt(want.length)));
  if (prefixed.length) return shortest(prefixed);
  const need = words(value);
  return shortest(named.filter(([, t]) => need.length > 0 && need.every((w) => words(t).includes(w))));
}

/**
 * @param {any} table
 * @param {import("./types").AdapterContext} context
 * @returns {import("./types").Adapter | undefined}
 */
export function createTableAdapter(table, context) {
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
  const events = { bubbles: true, cancelable: true };
  function setValue(el, value) {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, value);
    else el.value = value;
  }
  async function type(el, value) {
    if (!(el.tagName === "INPUT" || el.tagName === "TEXTAREA")) return false;
    // Typing starts with a key: a masked input (Workable's MM/YYYY dates,
    // 2026-12-05) ignores a value that arrives without a keydown before it.
    const key = { ...events, key: value.slice(-1) || "Unidentified" };
    el.dispatchEvent(new FocusEvent("focus", events));
    el.dispatchEvent(new KeyboardEvent("keydown", key));
    setValue(el, value);
    el.dispatchEvent(new InputEvent("input", { ...events, inputType: "insertText", data: value }));
    el.dispatchEvent(new KeyboardEvent("keyup", key));
    el.dispatchEvent(new Event("change", events));
    await commitControl(el, operation, events);
    return true;
  }
  function click(el) {
    el.dispatchEvent(new MouseEvent("mousedown", events));
    el.dispatchEvent(new MouseEvent("mouseup", events));
    el.click();
    return true;
  }
  function choose(select, value) {
    const options = [...select.options].filter((o) => o.value !== "");
    const option = alternatives(value).map((want) => matchOption(options, want, (o) => o.text)).find(Boolean);
    if (!option) return false;
    select.value = option.value;
    select.dispatchEvent(new Event("input", events));
    select.dispatchEvent(new Event("change", events));
    return true;
  }
  // A click is what a person does, and the page's own handler sees it.
  function check(input, on = true) {
    if (input.checked !== on) input.click();
    return input.checked === on;
  }
  function upload(input, file) {
    if (!file) return false;
    const transfer = new DataTransfer();
    transfer.items.add(file);
    input.files = transfer.files;
    input.dispatchEvent(new Event("input", events));
    input.dispatchEvent(new Event("change", events));
    return true;
  }
  const isPickerControl = (el) => el.getAttribute("role") === "combobox" || el.getAttribute("aria-haspopup") === "listbox";
  // A list that opens on click: open it, wait for its options, click the
  // one the value names. With none named, the options on offer go back to
  // the panel so the model can choose among them.
  async function pick(field, el, value) {
    const picker = field._picker;
    click(el);
    let options = [];
    await until(operation, () => (options = selectAll(picker.option).filter(visible)).length > 0, PICKER_WAIT_MS);
    const label = (o) => textOf(selectFirst(picker.label, o, true) || o);
    for (const want of alternatives(value)) {
      const option = matchOption(options, want, label);
      if (option) {
        click(option);
        await sleep(0);
        return true;
      }
    }
    field._seen = options.map(label).filter(Boolean).slice(0, 60);
    el.dispatchEvent(new KeyboardEvent("keydown", { ...events, key: "Escape" }));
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

  function factFields(scope) {
    const out = [];
    for (const spec of table.facts) {
      const el = selectFirst(spec.control, scope, spec.fact === "resume");
      if (!el) continue;
      out.push({ key: `fact:${spec.fact}`, label: labelOf(el) || spec.fact.replace(/_/g, " "), kind: controlKind(el, spec.fact), required: required(el), options: el.tagName === "SELECT" ? [...el.options].map((o) => clean(o.text)).filter(Boolean) : [], fact: spec.fact, _el: el });
    }
    for (const spec of table.entries || []) {
      const add = selectFirst(spec.add, scope, true);
      if (!add && !selectAll(spec.list, scope).length) continue;
      out.push({ key: `fact:${spec.fact}`, label: spec.fact, kind: "group", required: false, options: [], fact: spec.fact, _entry: spec, _el: add });
    }
    return out;
  }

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
        const label = clean(textOf(selectFirst(spec.label, box, true)));
        if (!label) continue;
        taken.add(anchor);
        const choiceText = (c) => clean(textOf(selectFirst(spec.choice_label, c.closest("label") || c.parentElement || c, true)) || c.value);
        let kind = el ? controlKind(el) : choices[0].type === "checkbox" && choices.length > 1 ? "multiselect" : "select";
        if (spec.picker && el) kind = "select";
        out.push({
          key: el?.name || el?.id || choices[0]?.name || `label:${label}`,
          label,
          kind,
          required: (el ? required(el) : choices.some(required)) || (!!spec.required && !!selectFirst(spec.required, box, true)),
          options: el?.tagName === "SELECT" ? [...el.options].filter((o) => o.value !== "").map((o) => clean(o.text)) : choices.map(choiceText),
          _el: el,
          _box: box,
          _choices: choices.map((c) => ({ el: c, text: choiceText(c) })),
          _picker: spec.picker && el ? spec.picker : null,
        });
      }
    }
    return out;
  }

  const formShown = () => {
    const scope = root();
    return !!scope && table.facts.some((f) => selectFirst(f.control, scope));
  };
  async function openForm() {
    const opener = table.open ? selectFirst(table.open, document) : null;
    if (!opener) return;
    click(opener);
    await until(operation, formShown);
  }

  async function read() {
    await operation.checkpoint();
    if (!formShown()) await openForm();
    const scope = root();
    if (!scope) return [];
    const facts = factFields(scope);
    const fields = [...facts, ...questionFields(scope, new Set(facts.map((f) => f._el).filter(Boolean)))];
    const at = (f) => f._el || f._box || f._choices?.[0]?.el;
    return fields.sort((a, b) => {
      const x = at(a);
      const y = at(b);
      if (!x || !y || x === y) return 0;
      return x.compareDocumentPosition(y) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
    });
  }

  // ---- filling ----------------------------------------------------------------
  async function put(field, el, value, file) {
    if (field.kind === "file" || el.type === "file") return upload(el, file);
    if (el.tagName === "SELECT") return choose(el, value);
    if (el.type === "checkbox" || el.type === "radio" || el.getAttribute("role") === "checkbox") {
      const on = !NO.test(clean(value));
      if (el.type) return check(el, on);
      if ((el.getAttribute("aria-checked") === "true") !== on) click(el);
      return true;
    }
    if (field._picker) return pick(field, el, value);
    return type(el, alternatives(value)[0] ?? "");
  }

  async function fillChoices(field, value) {
    let took = false;
    for (const want of alternatives(value)) {
      const choice = matchOption(field._choices.map((c) => c.el), want, (el) => field._choices.find((c) => c.el === el).text);
      if (!choice) continue;
      took = check(choice) || took;
      if (choice.type === "radio") break;
    }
    return took;
  }

  // One entry per profile row. A row the page already lists (its school or
  // company in a saved entry) is left as it is. Otherwise the row takes an
  // open editor not yet used, or the entry an add creates: the one that was
  // not there before, wherever the page puts it (Workable opens its editor
  // above the entries already saved). A control that already holds a value
  // keeps it.
  async function fillEntries(field) {
    const spec = field._entry;
    const controls = Object.values(spec.fields).map((c) => (typeof c === "string" ? c : c.control));
    const editable = (entry) => controls.some((c) => selectFirst(c, entry, true));
    const rows = (context.profile[spec.fact] || []).filter((row) => row && (row.school || row.company));
    const used = new Set();
    let wrote = false;
    for (const row of rows) {
      await operation.checkpoint();
      const scope = root() || document;
      const name = clean(row.school || row.company).toLowerCase();
      const entries = selectAll(spec.list, scope);
      if (entries.some((e) => !editable(e) && textOf(e).toLowerCase().includes(name))) continue;
      let entry = entries.find((e) => !used.has(e) && editable(e));
      if (!entry) {
        const before = new Set(entries);
        const add = selectFirst(spec.add, scope);
        if (!add || add.disabled) break;
        click(add);
        if (!(await until(operation, () => !!(entry = selectAll(spec.list, scope).find((e) => !before.has(e))), ENTRY_WAIT_MS))) break;
      }
      used.add(entry);
      for (const [key, control] of Object.entries(spec.fields)) {
        const value = rowValue(key, row, control);
        if (value === null) continue;
        const el = selectFirst(typeof control === "string" ? control : control.control, entry, true);
        if (!el || ((el.tagName === "INPUT" || el.tagName === "TEXTAREA") && el.type !== "checkbox" && el.value)) continue;
        wrote = (await put({ kind: "text" }, el, value, null)) || wrote;
      }
      if (spec.save) {
        const save = selectFirst(spec.save, entry);
        if (save) {
          click(save);
          await until(operation, () => !save.isConnected || !visible(save), ENTRY_WAIT_MS);
        }
      }
    }
    return wrote;
  }

  async function fill(field, value, file) {
    await operation.checkpoint();
    try {
      if (field.kind === "group") return await fillEntries(field);
      if (field._choices?.length && !field._el) return await fillChoices(field, value);
      const el = field._el;
      if (!el || !el.isConnected) return false;
      return await put(field, el, value, file);
    } catch (e) {
      if (isStopped(e)) throw e;
      return false;
    }
  }

  function current(field) {
    if (field.kind === "group") {
      const n = selectAll(field._entry.list, root() || document).length;
      return n ? `${n} entries` : "";
    }
    if (field._choices?.length && !field._el) return field._choices.filter((c) => c.el.checked).map((c) => c.text).join(" | ");
    const el = field._el;
    if (!el || !el.isConnected) return "";
    if (el.type === "file") return el.files?.[0]?.name || "";
    if (el.tagName === "SELECT") return el.value ? clean(el.selectedOptions[0]?.text) : "";
    if (el.type === "checkbox") return el.checked ? "Yes" : "";
    if (el.getAttribute("role") === "checkbox") return el.getAttribute("aria-checked") === "true" ? "Yes" : "";
    if (el.type === "radio") return el.checked ? labelOf(el) : "";
    return el.value || "";
  }

  const button = (selector) => (selector ? selectFirst(selector, document) : null);
  const submitted = () => table.done.some((d) => (typeof d === "string" ? selectAll(d).length > 0 : clean(document.body?.innerText || document.body?.textContent).includes(d.text)));
  const errors = () => selectAll('[aria-invalid="true"]', root() || document).map((el) => labelOf(el) || el.name || el.id);

  return {
    host: table.system,
    ready: () => formShown() || !!(table.open && selectFirst(table.open, document)),
    read,
    fill,
    current,
    submitButton: () => button(table.submit),
    nextButton: () => button(table.next),
    applyButton: () => button(table.open),
    submitted,
    errors,
  };
}
