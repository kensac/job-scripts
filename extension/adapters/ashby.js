import { commitControl, setNative, until } from "./dom";
import { alternatives } from "./alternatives";
import { AshbySaves } from "./ashby-save";
import { searchAshby } from "./ashby-search";
import { bestPlace } from "./places";
// Ashby's hosted application form (jobs.ashbyhq.com/<org>/<id>/application).
//
// Field shapes observed on live forms on 2026-09-07: a labelled wrapper
// contains one control or a row of choice buttons. Small choice sets use
// radios; larger sets use searchable dropdowns. Dropdown results appear
// under RESULT or PORTAL_RESULT below and require a pointer sequence.
// Wrapper control ids identify drafts; a radio group's shared name is its key.
//
// Education has one repeatable entry per school. The reader exposes the
// entries as one group and fills them from the profile's education rows.
/** @param {import("./types").AdapterContext} context */
export function createAdapter(context) {
  const WRAP = ".ashby-application-form-field-entry";
  const RESULT = ".ashby-application-form-input-autocomplete-popup-result";
  const PORTAL_RESULT = '[id^="floating-ui-"] [role="option"], [data-floating-ui-portal] [role="option"]';
  const EDU_ENTRY = '[class*="repeatableEducationEntry"]';
  const EDU_ADD = 'button[class*="repeatableEducationAddButton"]';
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const sleep = (ms) => context.operation.sleep(ms);
  // Ashby's system fields keep their path on every form, so the reader names
  // their fact and the label is not read for them. The location question
  // is worded "Location", "Where are you currently located?" or "Where do
  // you plan on working from (for payroll tax purposes)?".
  const FACT_BY_PATH = { _systemfield_name: "full_name", _systemfield_email: "email", _systemfield_location: "location" };

  const keydown = (el, key, keyCode) =>
    el.dispatchEvent(new KeyboardEvent("keydown", { key, code: key, keyCode, bubbles: true }));
  const pointer = (el) => {
    for (const type of ["pointerdown", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true }));
    }
  };

  const control = (box) => box.querySelector("input:not([type=hidden]), textarea, select");
  // A combobox by any of the marks Ashby has given it: the class, the
  // role, the aria hint, or the "Start typing..." placeholder.
  const isAuto = (ctl) =>
    !!ctl &&
    (/autocomplete/.test(ctl.className) ||
      ctl.getAttribute("role") === "combobox" ||
      ctl.getAttribute("aria-autocomplete") === "list" ||
      (!ctl.type || ctl.type === "text") && ctl.placeholder === "Start typing...");
  // A row of choice buttons: the yes/no pair, or any set of two or more
  // in a wrapper with no other control. The combobox toggle is not one.
  const choiceButtons = (box) =>
    [...box.querySelectorAll("button")].filter(
      (b) => !/toggleButton|clear/i.test(b.className) && b.innerText.trim() && !/^(add|remove|replace|upload|browse|choose)/i.test(b.innerText.trim()),
    );
  const yesno = (box) => choiceButtons(box).filter((b) => /^(yes|no)$/i.test(b.innerText.trim()));
  const isOn = (b) =>
    b.getAttribute("aria-pressed") === "true" || b.getAttribute("aria-checked") === "true" || /_active_|selected|checked|active/.test(b.className);
  // The SMS and WhatsApp consent radios Ashby nests under a phone input
  // belong to neither the phone field nor its answer. They are optional,
  // save through their own mutation, and are left to the person.
  const TEXTING_CONSENT = ".ashby-application-form-texting-consent-description";
  const choices = (box) =>
    [...box.querySelectorAll("input[type=radio], input[type=checkbox]")]
      .filter((input) => !input.closest(TEXTING_CONSENT))
      .map((input) => ({
        input,
        text: ((input.id && box.querySelector(`label[for="${CSS.escape(input.id)}"]`)) || input.closest("label"))?.innerText.trim() || "",
      }));
  const clean = (s) => (s || "").replace(/\s+/g, " ").replace(/\s*\*$/, "").trim();
  const labelOf = (box) => clean(box.querySelector("label, legend")?.innerText);
  const required = (box) => !!box.querySelector('[required], [aria-required="true"]') ||
    [...(box.querySelector(".ashby-application-form-question-title")?.classList || [])].some(name => name.startsWith("_required_"));
  const results = () => [...document.querySelectorAll(`${RESULT}, ${PORTAL_RESULT}`)];

  // The dropdown's full list, read once at read time: open, collect, close.
  async function listOptions(ctl) {
    ctl.focus({ preventScroll: true });
    keydown(ctl, "ArrowDown", 40);
    await sleep(350);
    const texts = results().map((o) => o.innerText.trim()).filter(Boolean);
    keydown(ctl, "Escape", 27);
    ctl.blur();
    await sleep(100);
    return texts;
  }

  function kindOf(box, ctl) {
    if (yesno(box).length === 2) return "yesno";
    if (!ctl && choiceButtons(box).length >= 2) return "select";
    if (!ctl) return "unknown";
    if (ctl.tagName === "TEXTAREA") return "long";
    if (ctl.tagName === "SELECT" || isAuto(ctl)) return "select";
    if (ctl.type === "file") return "file";
    if (ctl.type === "number") return "number";
    if (ctl.type === "date" || /date/i.test(ctl.placeholder || "")) return "date";
    return "text";
  }

  function keyOf(box, ctl, text) {
    const withId = ctl && (ctl.id || ctl.name) ? ctl.id || ctl.name : null;
    return withId || box.querySelector("[id]")?.id || "label:" + text;
  }

  async function read() {
    await context.operation.checkpoint();
    const out = [];
    const boxes = [...document.querySelectorAll(`${WRAP}, fieldset`)].filter(
      (b) => !b.parentElement.closest(`${WRAP}, fieldset`) && !b.closest(EDU_ENTRY),
    );
    for (const box of boxes) {
      const text = labelOf(box);
      // The yes/no pair carries a hidden checkbox, so it is checked first.
      const opts = yesno(box).length === 2 ? [] : choices(box);
      if (opts.length) {
        const multi = opts[0].input.type === "checkbox";
        out.push({
          key: opts[0].input.name || "label:" + text,
          label: text,
          kind: multi ? "multiselect" : "select",
          required: required(box),
          options: opts.map((o) => o.text),
          _box: box,
          _group: true,
        });
        continue;
      }
      const ctl = control(box);
      const kind = kindOf(box, ctl);
      let options = [];
      if (kind === "yesno") options = yesno(box).map((b) => b.innerText.trim());
      else if (!ctl && kind === "select") options = choiceButtons(box).map((b) => b.innerText.trim());
      else if (ctl && ctl.tagName === "SELECT") options = [...ctl.options].map((o) => o.text).filter(Boolean);
      // A dropdown in a fieldset is a fixed list worth reading; the location
      // box in a wrapper searches the world and is filled by typing.
      else if (isAuto(ctl) && box.tagName === "FIELDSET") options = await listOptions(ctl);
      out.push({
        key: keyOf(box, ctl, text),
        fact: FACT_BY_PATH[box.getAttribute("data-field-path") || ctl?.id] || null,
        label: text,
        kind,
        required: required(box),
        options,
        _box: box,
        _buttons: !ctl && kind === "select",
      });
    }
    // The education widget, once, filled from the profile's rows.
    const add = document.querySelector(EDU_ADD);
    const entry = document.querySelector(EDU_ENTRY);
    if (add || entry) {
      const box = (add || entry).closest(WRAP) || (add || entry).parentElement;
      out.push({ key: "education", label: "Education", kind: "group", fact: "education", required: false, options: [], _box: box, _edu: true });
    }
    return out;
  }

  // ---- education -----------------------------------------------------------
  function parseDate(s) {
    if (!s) return null;
    const t = String(s).trim();
    let m = t.match(/^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?$/);
    if (m) return { y: +m[1], m: +m[2] };
    m = t.match(/^(\d{1,2})\/(?:(\d{1,2})\/)?(\d{4})$/);
    if (m) return { y: +m[3], m: +m[1] };
    m = t.match(/^([A-Za-z]{3,9})\.?\s+(\d{4})$/);
    if (m) {
      const idx = MONTHS.findIndex((n) => n.toLowerCase().startsWith(m[1].slice(0, 3).toLowerCase()));
      if (idx >= 0) return { y: +m[2], m: idx + 1 };
    }
    m = t.match(/^(\d{4})$/);
    if (m) return { y: +m[1], m: 1 };
    return null;
  }
  function chooseSelect(sel, wants) {
    const low = wants.filter(Boolean).map((w) => String(w).toLowerCase());
    const opt = [...sel.options].find((o) => low.includes(o.text.trim().toLowerCase()) || low.includes(o.value.toLowerCase()));
    if (!opt) return false;
    sel.value = opt.value;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }
  // The month and year selects that follow the date's label in an entry.
  function setDate(entry, which, d) {
    if (!d) return;
    const lab = entry.querySelector(`label[for*="education_history-${which}"]`);
    const after = [...entry.querySelectorAll("select")].filter((s) => !lab || lab.compareDocumentPosition(s) & Node.DOCUMENT_POSITION_FOLLOWING);
    const [month, year] = after;
    if (month) chooseSelect(month, [MONTHS[d.m - 1], String(d.m), String(d.m).padStart(2, "0")]);
    if (year) chooseSelect(year, [String(d.y)]);
  }
  const schoolBox = (entry) => {
    const lab = entry.querySelector('label[for*="education_history-school"]');
    const combos = [...entry.querySelectorAll('input[role="combobox"], input[id*="education_history-school"]')];
    return combos.find((c) => !lab || lab.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING) || combos[0] || null;
  };
  const eduRows = () => ((context.profile).education || []).filter((r) => r && r.school);
  // A profile value may list alternatives for pickers ("Bachelor of Science
  // | BS"); a text box takes the first.
  const firstAlt = (v) => String(v ?? "").split("|")[0].trim();

  function eduCurrent() {
    const n = [...document.querySelectorAll(EDU_ENTRY)].filter((e) => schoolBox(e)?.value).length;
    return n ? `${n} entries` : "";
  }

  async function fillEducation(rows) {
    let filled = 0;
    for (let i = 0; i < rows.length; i++) {
      let entries = [...document.querySelectorAll(EDU_ENTRY)];
      if (entries.length <= i) {
        const add = document.querySelector(EDU_ADD);
        if (!add) break;
        add.click();
        for (let t = 0; t < 20 && document.querySelectorAll(EDU_ENTRY).length <= i; t++) await sleep(150);
        entries = [...document.querySelectorAll(EDU_ENTRY)];
        if (entries.length <= i) break;
      }
      const entry = entries[i];
      const row = rows[i];
      const school = schoolBox(entry);
      // The school list is a search over institutions: only a result that
      // is the school, never the first thing offered.
      if (school && !school.value) await pickFromList(school, row.school, { strict: true });
      const degree = entry.querySelector('input[id*="education_history-degree"], select[id*="education_history-degree"]');
      if (degree && row.degree) {
        if (degree.tagName === "SELECT") chooseSelect(degree, alternatives(row.degree));
        else if (isAuto(degree)) await pickFromList(degree, row.degree);
        else setNative(degree, firstAlt(row.degree));
      }
      const major = entry.querySelector('input[id*="education_history-major"]');
      if (major && row.field) setNative(major, firstAlt(row.field));
      setDate(entry, "startDate", parseDate(row.start));
      setDate(entry, "endDate", parseDate(row.end));
      filled++;
    }
    return filled > 0;
  }

  function current(field) {
    const box = field._box;
    if (field._edu) return eduCurrent();
    if (field._group) {
      return choices(box)
        .filter((o) => o.input.checked)
        .map((o) => o.text)
        .join(" | ");
    }
    if (field.kind === "yesno" || field._buttons) {
      const on = choiceButtons(box).find(isOn);
      return on ? on.innerText.trim() : "";
    }
    const ctl = control(box);
    if (!ctl) return "";
    if (ctl.type === "file") return ctl.files && ctl.files.length ? ctl.files[0].name : "";
    return ctl.value || "";
  }

  // Type into a dropdown or search box and take a result. Alternatives
  // ("New York, NY, United States | New York") are tried in order until
  // one produces a result; a fixed list wants the exact option text. With
  // strict set, only a result that is the text or starts with it is taken.
  // The next alternative is typed over the last one: emptying the input
  // saves no value for the field. The location takes the person's place
  // among the geocoder's results, never whichever it listed first.
  async function pickFromList(ctl, value, { strict = false, place = false } = {}) {
    for (const want of alternatives(value)) {
      const found = await searchAshby(ctl, want, context.operation, () => {
        ctl.focus({ preventScroll: true });
        setNative(ctl, want);
      }, results);
      const low = want.toLowerCase();
      const hit = place
        ? bestPlace(found, (o) => o.innerText, value, want, context.profile)
        : found.find((o) => o.innerText.trim().toLowerCase() === low) ||
          found.find((o) => o.innerText.trim().toLowerCase().startsWith(low)) ||
          (strict ? null : found[0]);
      if (!hit) continue;
      pointer(hit);
      // Choosing a result closes the popup. The input shows the chosen name
      // only when it differs from the saved one, until the input is left.
      return until(context.operation, () => ctl.getAttribute("aria-expanded") !== "true" && !hit.isConnected);
    }
    // Leaving the input puts back the saved value's name.
    ctl.blur();
    return false;
  }

  // Each field's save is confirmed by settle(), not before the next field
  // is written (ashby-save.ts says why that is safe). A file's save is the
  // one that follows its upload, so settle() is also the end of the upload.
  const saves = new AshbySaves(context.operation);
  async function fill(field, value, file) {
    const path = field._box.closest("[data-field-path]")?.getAttribute("data-field-path");
    if (path && !field._edu) {
      field._trace = ["Written; the site's save is confirmed once the page is filled"];
      return saves.save(field.key, path, () => fillControl(field, value, file));
    }
    return fillControl(field, value, file);
  }

  async function fillControl(field, value, file) {
    await context.operation.checkpoint();
    const box = field._box;
    const want = String(value ?? "").trim().toLowerCase();
    if (field._edu) return fillEducation(eduRows());
    if (field._group) {
      let took = false;
      for (const part of alternatives(want)) {
        const opt = choices(box).find((o) => o.text.toLowerCase() === part);
        if (!opt) continue;
        if (!opt.input.checked) {
          // A label's click focuses its radio, and focusing scrolls the page
          // to it unless the radio already has focus: focused first without
          // scrolling, the page stays where the person left it.
          opt.input.focus({ preventScroll: true });
          (box.querySelector(`label[for="${CSS.escape(opt.input.id)}"]`) || opt.input).click();
        }
        took = true;
        if (field.kind !== "multiselect") break;
      }
      return took;
    }
    if (field.kind === "yesno" || field._buttons) {
      const wants = alternatives(want);
      const btn = choiceButtons(box).find((b) => wants.includes(b.innerText.trim().toLowerCase()));
      if (!btn) return false;
      btn.click();
      return true;
    }
    const ctl = control(box);
    if (!ctl) return false;
    if (field.kind === "file") {
      if (!file) return false;
      const dt = new DataTransfer();
      dt.items.add(file);
      ctl.files = dt.files;
      ctl.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    }
    if (ctl.tagName === "SELECT") {
      const opt = [...ctl.options].find((o) => o.text.trim().toLowerCase() === want);
      if (!opt) return false;
      ctl.value = opt.value;
      ctl.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    }
    if (isAuto(ctl)) return pickFromList(ctl, value, { place: field.fact === "location" });
    ctl.focus({ preventScroll: true });
    setNative(ctl, value);
    await commitControl(ctl, context.operation);
    return true;
  }

  function submitButton() {
    return (
      document.querySelector("button.ashby-application-form-submit-button") ||
      [...document.querySelectorAll("button")].find((b) => /submit application/i.test(b.innerText))
    );
  }
  // The posting page's link to its own form, for a page that has not
  // opened it yet.
  const applyButton = () => [...document.querySelectorAll('a[href$="/application"]')].find((a) => a.offsetParent) || null;

  // The confirmation screen Ashby shows once the application is in. The
  // form is gone by then, so the values are read before the click lands.
  const submitted = () => !!document.querySelector('[class*="application-form-success-container"]');

  // The list Ashby shows above the form when a submit is refused
  // ("Your form needs corrections", one item per field; Shield, 2026-12-02).
  const errors = () =>
    [...document.querySelectorAll('[class*="_errorsContainer_"] li')]
      .filter((e) => e.getClientRects().length)
      .map((e) => e.innerText.replace(/\s+/g, " ").trim())
      .filter(Boolean);

  return {
    host: "ashby",
    errors,
    ready: () => !!document.querySelector(`${WRAP}, fieldset`),
    read,
    fill,
    settle: () => saves.settle(),
    current,
    submitButton,
    applyButton,
    submitted,
  };
}
