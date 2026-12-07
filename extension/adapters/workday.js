import { commitControl, setNative, until } from "./dom";
import { alternatives } from "./alternatives";

// Workday's candidate application (*.myworkdayjobs.com, *.myworkdaysite.com).
//
// Every question on a page is a `formField-<name>` box. The name is
// Workday's own for the standard fields (legalName--firstName, countryRegion,
// phoneNumber) and the question's 32-hex id on the questionnaire pages. The
// widget inside the box decides how it is answered, and each widget is
// answered the one way it takes: every step waits for what the page shows
// next, and a fill counts only once the page shows the answer back. What
// each attempt saw rides on the field (`_trace`) into the page report.
//
// The markup this reader is built from: Walmart's form (walmart.wd504,
// observed live and in a page report, 2026-12-02) and FIS's (fis.wd5, 24
// page reports, 2026-10-11). The table this reader replaced matched each
// field by exact-shape XPath and exact option text and waited out a timeout
// when nothing matched: Walmart's "How Did You Hear About Us?" was never
// found and its Degree hung on "Bachelor's" against "Bachelors".

/** @param {import("./types").AdapterContext} context */
export function createAdapter(context) {
  const BOX = '[data-automation-id^="formField-"]';
  // The account sign-in and creation forms are Workday's, not the employer's.
  const SIGN_IN = '[data-automation-id="signInContent"]';
  const REVIEW = '[data-automation-id="applyFlowReviewPage"], [data-automation-id="reviewJobApplicationPage"]';

  // The facts the page's own field names say a field holds. A field not
  // named here is resolved by its label on the server.
  const FACTS = {
    source: "referral_source",
    country: "country",
    "legalName--firstName": "first_name",
    "legalName--lastName": "last_name",
    "legalName--middleName": "middle_name",
    addressLine1: "address",
    addressLine2: "address_2",
    city: "city",
    countryRegion: "state",
    postalCode: "postal_code",
    email: "email",
    phoneType: "phone_type",
    countryPhoneCode: "phone_country",
    phoneNumber: "phone_digits",
    gender: "gender",
    ethnicity: "ethnicity",
    hispanicOrLatino: "hispanic",
    veteranStatus: "veteran",
    disabilityStatus: "disability",
    dateSignedOn: "today",
    // The disability self-identification form's "Name *".
    name: "full_name",
  };
  // Left to the person, never filled and never offered to the model. The
  // phone extension took the whole phone number in 19 of 19 stored reports,
  // by its label ("Phone Extension" reads as a phone). A preferred name is
  // the person's to give: ticking "I have a preferred name" filled it with
  // the first name (2026-09-08).
  const isPersons = (name) => name === "extension" || name === "phoneExtension" || name === "preferredCheck" || name.startsWith("preferredName--");

  const clean = (s) => (s || "").replace(/\s+/g, " ").replace(/\s*\*\s*$/, "").trim();
  const textOf = (el) => clean(el?.textContent);
  // Answers and options compared without case, accents, spacing or
  // punctuation: the profile's "Bachelor's" is Walmart's "Bachelors".
  const norm = (s) =>
    String(s || "")
      .normalize("NFKD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase()
      .replace(/['’.]/g, "")
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  // The option an answer names: the first alternative an option equals,
  // else the first an option begins with as whole words ("United States"
  // is "United States of America", "Asian" is "Asian (United States of
  // America)"). None is a prompt false, never a wait.
  function matchOption(items, wants, textFn) {
    const texts = items.map((el) => norm(textFn(el)));
    for (const want of wants.map(norm).filter(Boolean)) {
      const i = texts.indexOf(want);
      if (i >= 0) return items[i];
    }
    for (const want of wants.map(norm).filter(Boolean)) {
      const i = texts.findIndex((t) => t.startsWith(`${want} `));
      if (i >= 0) return items[i];
    }
    return null;
  }

  const keydown = (el, key, keyCode) => {
    const init = { key, code: key, keyCode, which: keyCode, bubbles: true, cancelable: true };
    el.dispatchEvent(new KeyboardEvent("keydown", init));
    el.dispatchEvent(new KeyboardEvent("keyup", init));
  };

  // ---- the page's fields ----------------------------------------------------

  const nameOf = (box) => box.getAttribute("data-automation-id").slice("formField-".length);
  const boxes = () =>
    [...document.querySelectorAll(BOX)].filter((b) => !b.closest(SIGN_IN) && !b.parentElement?.closest(BOX));

  // The widget a box holds, in the order that tells them apart: a listbox's
  // box also holds a text input that mirrors the button, and a search
  // picker's holds a text input of its own.
  function widgetOf(box) {
    const file = box.querySelector('input[type="file"]');
    if (file) return { type: "file", ctl: file };
    const date = box.querySelector('[data-automation-id="dateInputWrapper"]');
    if (date) return { type: "date", ctl: date };
    const picker = box.querySelector('[data-uxi-widget-type="multiselect"]');
    if (picker) return { type: "picker", ctl: picker };
    const listbox = box.querySelector('button[aria-haspopup="listbox"]');
    if (listbox) return { type: "listbox", ctl: listbox };
    const checks = box.querySelectorAll('input[type="checkbox"]');
    if (checks.length > 1) return { type: "checkgroup", ctl: checks[0] };
    if (checks.length === 1) return { type: "checkbox", ctl: checks[0] };
    const radio = box.querySelector('input[type="radio"]');
    if (radio) return { type: "radio", ctl: radio };
    const area = box.querySelector("textarea");
    if (area) return { type: "long", ctl: area };
    const input = box.querySelector('input:not([type="hidden"])');
    if (input) return { type: "text", ctl: input };
    return null;
  }

  // A question's words: its legend (a date, a checkbox group, a
  // questionnaire question in rich text) or its label.
  function rawLabel(box) {
    const legend = box.querySelector("legend");
    const label = legend ? legend.querySelector('[data-automation-id="richText"]') || legend : box.querySelector("label");
    return label?.textContent || "";
  }
  const isRequired = (box) => /\*\s*$/.test(rawLabel(box).trim()) || !!box.querySelector('[aria-required="true"]');

  // A choice box's words: the label for it, or the label around it.
  const boxLabel = (input) =>
    textOf((input.id && document.querySelector(`label[for="${CSS.escape(input.id)}"]`)) || input.closest("label"));
  const isChecked = (input) => input.checked || input.getAttribute("aria-checked") === "true";

  // The heading of the section a box sits in ("Resume/CV").
  function sectionHeading(el) {
    const section = el.closest('[role="group"][aria-labelledby$="-section"]');
    const id = section?.getAttribute("aria-labelledby");
    return id ? textOf(document.getElementById(id)) : "";
  }

  // ---- repeatable sections ---------------------------------------------------

  // Work Experience and Education are sections of numbered entries
  // (`h5#Work-Experience-2-panel`), added one at a time by the section's
  // Add button. Workday numbers an entry's fields from a running counter,
  // not its position (workExperience-10, -35, -64 for the first three on
  // FIS's form, 2026-10-11), so an entry is addressed by its place in the
  // section. A section is told apart by its entries' field ids, or by its
  // heading's id before it has any.
  const SECTION = '[role="group"][aria-labelledby$="-section"]';
  const ENTRY = '[role="group"][aria-labelledby$="-panel"]';
  function sectionKind(section) {
    if (section.querySelector('[data-fkit-id^="workExperience-"]')) return "experience";
    if (section.querySelector('[data-fkit-id^="education-"]')) return "education";
    const id = section.getAttribute("aria-labelledby") || "";
    if (/^(work-experience|work-history|employment)/i.test(id)) return "experience";
    if (/^education/i.test(id)) return "education";
    return null;
  }
  const groupSections = () => [...document.querySelectorAll(SECTION)].filter((s) => !s.closest(SIGN_IN) && sectionKind(s));
  const entriesOf = (section) => [...section.querySelectorAll(ENTRY)];
  // The section's own Add button, not one inside an entry.
  const addButtonOf = (section) =>
    [...section.querySelectorAll('button[data-automation-id="add-button"]')].filter((b) => !b.closest(ENTRY)).pop() || null;

  // A profile row's value for each field of an entry. The key field names
  // the row an existing entry already holds.
  const ENTRY_FIELDS = {
    experience: [
      ["jobTitle", "title"],
      ["companyName", "company"],
      ["location", "location"],
      ["currentlyWorkHere", "current"],
      ["startDate", "start"],
      ["endDate", "end"],
      ["roleDescription", "description"],
    ],
    education: [
      ["schoolName", "school"],
      ["degree", "degree"],
      ["fieldOfStudy", "field"],
      ["gradeAverage", "gpa"],
      ["firstYearAttended", "start"],
      ["lastYearAttended", "end"],
      ["startDate", "start"],
      ["endDate", "end"],
    ],
  };
  const KEY_FIELD = { experience: ["companyName", "company"], education: ["schoolName", "school"] };
  const rowsFor = (kind) =>
    (Array.isArray(context.profile[kind]) ? context.profile[kind] : []).filter((row) =>
      row && (kind === "education" ? row.school : row.company || row.title),
    );
  const entryBox = (entry, name) => entry.querySelector(`[data-automation-id="formField-${name}"]`);

  // ---- reading ---------------------------------------------------------------

  // What each listbox offers, read once per button: opening one is a few
  // page round trips, and the form is read again after every fill pass.
  const listed = new WeakMap();

  /** @returns {Promise<import("./types").FormField[]>} */
  async function read() {
    await context.operation.checkpoint();
    if (document.querySelector(REVIEW)) return [];
    const out = [];
    const keys = new Set();
    for (const section of groupSections()) {
      const kind = sectionKind(section);
      out.push({
        key: kind,
        label: textOf(document.getElementById(section.getAttribute("aria-labelledby"))),
        kind: "group",
        required: false,
        options: [],
        fact: kind,
        _box: section,
        _section: section.getAttribute("aria-labelledby"),
      });
    }
    const inGroup = (box) => groupSections().some((s) => s.contains(box));
    for (const box of [...boxes(), ...looseUploads()]) {
      if (inGroup(box)) continue;
      const w = widgetOf(box);
      if (!w) continue;
      const name = box.hasAttribute("data-automation-id") && box.getAttribute("data-automation-id").startsWith("formField-") ? nameOf(box) : "";
      const field = await describe(box, name, w);
      // A name the page repeats (a Websites entry's url) is told apart by
      // its control.
      if (keys.has(field.key)) field.key = w.ctl.id || box.getAttribute("data-fkit-id") || `${field.key}-${keys.size}`;
      keys.add(field.key);
      out.push(field);
    }
    return out.sort((a, b) => (a._box.compareDocumentPosition(b._box) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
  }

  // An upload outside any formField box: the "Autofill with Resume" start
  // page carries one of its own.
  const looseUploads = () =>
    [...document.querySelectorAll('input[type="file"][data-automation-id="file-upload-input-ref"]')]
      .filter((input) => !input.closest(BOX) && !input.closest(SIGN_IN))
      .map((input) => input.closest('[data-automation-id="attachments-FileUpload"], [data-automation-id="resumeUpload"], [data-automation-id="quickApplyUpload"]') || input.parentElement);

  async function describe(box, name, w) {
    const base = { _box: box, _fkit: box.getAttribute("data-fkit-id"), _w: w.type };
    if (w.type === "file") {
      // One field, the section's: the box's own label is "Upload a file
      // (5MB max)" and the section heading says what the file is
      // ("Resume/CV" on FIS's form, 2026-10-11, where the box's name is
      // empty).
      const label = sectionHeading(box) || clean(rawLabel(box)) || "Resume/CV";
      const resume = /resume|\bcv\b/i.test(label);
      return { ...base, key: name || (resume ? "resume" : w.ctl.id || "attachment"), label, kind: "file", required: isRequired(box), options: [], fact: resume ? "resume" : null };
    }
    const label = clean(rawLabel(box)) || clean(w.ctl.getAttribute("aria-label"));
    const person = isPersons(name);
    const field = { ...base, key: name || w.ctl.id, label, required: isRequired(box), options: [], fact: FACTS[name] || null, kind: "text" };
    if (person) {
      field._person = true;
      field.fact = null;
    }
    if (w.type === "date") field.kind = "date";
    else if (w.type === "long") field.kind = "long";
    else if (w.type === "listbox") {
      field.kind = "select";
      if (!person) field.options = await listboxTexts(w.ctl);
    } else if (w.type === "picker") field.kind = isMulti(box, field.fact) ? "multiselect" : "select";
    else if (w.type === "checkgroup" || w.type === "radio") {
      field.kind = "select";
      field.options = choiceInputs(box).map(boxLabel);
    } else if (w.type === "checkbox") {
      // One box is a consent or a statement; its label is the one option.
      field.kind = "multiselect";
      field.options = [boxLabel(w.ctl) || label];
    }
    return field;
  }
  const choiceInputs = (box) => [...box.querySelectorAll('input[type="checkbox"], input[type="radio"]')];

  // ---- the value each widget shows --------------------------------------------

  const boxOf = (field) =>
    field._box?.isConnected ? field._box : (field._fkit && document.querySelector(`[data-fkit-id="${CSS.escape(field._fkit)}"]`)) || field._box;
  const uploadedNames = (box) => [...box.querySelectorAll('[data-automation-id="file-upload-item-name"]')].map(textOf).filter(Boolean);

  function valueOf(box) {
    const w = widgetOf(box);
    if (!w) return "";
    switch (w.type) {
      case "file":
        return uploadedNames(box).join(" | ") || w.ctl.files?.[0]?.name || "";
      case "date":
        return dateValue(box);
      case "picker":
        return chips(box).join(" | ");
      case "listbox":
        return listboxValue(w.ctl);
      case "checkgroup":
      case "radio":
        return choiceInputs(box).filter(isChecked).map(boxLabel).join(" | ");
      case "checkbox":
        return isChecked(w.ctl) ? boxLabel(w.ctl) || "Yes" : "";
      default:
        return w.ctl.value || "";
    }
  }

  function current(field) {
    if (field.kind === "group") return groupCurrent(field);
    const box = boxOf(field);
    return box ? valueOf(box) : "";
  }

  // ---- listboxes ---------------------------------------------------------------

  // A `button[aria-haspopup=listbox]` opens on a click into a
  // `ul[role=listbox]` it names by aria-controls, portalled to the end of
  // the body; each `li[role=option]` carries the option's id as data-value
  // and "Select One" carries none (FIS, 2026-10-11). The button shows the
  // chosen option's text; its value attribute is that id, never the answer,
  // and is empty while nothing is chosen.
  const listboxValue = (button) => (button.getAttribute("value") ? textOf(button) : "");
  const isOpen = (button) => button.getAttribute("aria-expanded") === "true" && !!openListOf(button);
  function openListOf(button) {
    const id = button.getAttribute("aria-controls");
    const named = id && document.getElementById(id);
    if (named && named.getAttribute("role") === "listbox") return named;
    // A list that names no button: the open one outside any field.
    return [...document.querySelectorAll('ul[role="listbox"]')].filter((ul) => !ul.closest(BOX)).pop() || null;
  }
  const realOptions = (list) => [...list.querySelectorAll('li[role="option"]')].filter((li) => li.getAttribute("data-value") !== "");

  async function openListbox(button) {
    if (isOpen(button)) return true;
    await dismissPopups();
    button.click();
    return until(context.operation, () => isOpen(button));
  }
  async function closeListbox(button) {
    if (!isOpen(button)) return;
    keydown(openListOf(button), "Escape", 27);
    if (isOpen(button)) keydown(button, "Escape", 27);
    await until(context.operation, () => !isOpen(button));
  }
  async function listboxTexts(button) {
    if (listed.has(button)) return listed.get(button);
    if (!(await openListbox(button))) return [];
    const texts = realOptions(openListOf(button)).map(textOf);
    await closeListbox(button);
    listed.set(button, texts);
    return texts;
  }

  async function pickListbox(button, wants, trace) {
    if (!(await openListbox(button))) {
      trace.push("did not open");
      return false;
    }
    // A listbox in a newly added entry opens before its options arrive
    // (Walmart's Degree, 2026-12-03): read them once they are there.
    await until(context.operation, () => realOptions(openListOf(button)).length > 0);
    const options = realOptions(openListOf(button));
    const hit = matchOption(options, wants, textOf);
    trace.push(`options:${options.length}`);
    if (!hit) {
      trace.push("no option matches");
      await closeListbox(button);
      return false;
    }
    const chosen = textOf(hit);
    hit.click();
    const took = await until(context.operation, () => listboxValue(button) === chosen);
    trace.push(took ? `chose ${chosen}` : `${chosen} not shown`);
    return took;
  }

  // ---- search pickers ------------------------------------------------------------

  // A `[data-uxi-widget-type=multiselect]` with a search input. Opened, it
  // lists categories to browse; the one way to an answer, verified live on
  // Walmart's "How Did You Hear About Us?" (2026-12-02), is to click the
  // input, type the answer, press Enter, wait for "Search Results", and
  // click the result that names the answer. The same leaf can be listed
  // under two categories; the first is taken. A chosen answer shows as a
  // chip in the field.
  // A prompt that takes several answers (Skills) takes every alternative;
  // one marked single, or one that holds a profile fact (the referral
  // source), takes the first alternative that lands.
  const isMulti = (box, fact) => !fact && !box.querySelector('[data-automation-type="singleSelectPrompt"]');
  const pickerInput = (box) =>
    box.querySelector('input[data-uxi-widget-type="selectinput"]') || box.querySelector('[data-uxi-widget-type="multiselect"] input');
  const CHIP = '[data-automation-id="selectedItem"]';
  const chipText = (chip) =>
    clean(
      chip.querySelector("[data-automation-label]")?.getAttribute("data-automation-label") ||
        chip.getAttribute("title") ||
        chip.textContent,
    ).replace(/,\s*press delete to clear value$/i, "");
  const chips = (box) => [...box.querySelectorAll(CHIP)].map(chipText).filter(Boolean);
  const POPUP = '[data-automation-activepopup="true"], [data-automation-id="activeListContainer"]';
  const popup = () => [...document.querySelectorAll(POPUP)].pop() || null;
  const resultText = (el) => clean(el.getAttribute("data-automation-label") || el.textContent);
  // The results of the open search: its leaves before anything else, and
  // nothing inside a chip, which repeats a chosen option's markup.
  function results() {
    const scope = popup() || document;
    const all = [...scope.querySelectorAll('[data-automation-id="promptOption"]')].filter((o) => !o.closest(CHIP));
    const leaves = all.filter((o) => o.closest('[data-automation-id="promptLeafNode"]'));
    return leaves.length ? leaves : all;
  }
  const searchSettled = () => {
    const words = (popup() || document.body).textContent || "";
    return (/search results/i.test(words) && results().length > 0) || /no items|no results|no matches/i.test(words);
  };
  // Typed a key at a time: the search filters on keystrokes, and a value
  // set whole left Workday's country-code search unfiltered (2026-09-08).
  function typeInto(input, text) {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    if (!setter) throw new Error("This control has no native value setter");
    setter.call(input, "");
    input.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "deleteContentBackward" }));
    let typed = "";
    for (const ch of text) {
      const key = { key: ch, bubbles: true, cancelable: true };
      input.dispatchEvent(new KeyboardEvent("keydown", key));
      input.dispatchEvent(new KeyboardEvent("keypress", key));
      typed += ch;
      setter.call(input, typed);
      input.dispatchEvent(new InputEvent("input", { bubbles: true, data: ch, inputType: "insertText" }));
      input.dispatchEvent(new KeyboardEvent("keyup", key));
    }
  }

  async function pickSearch(box, wants, multi, trace, field) {
    const seen = [];
    let took = false;
    for (const want of wants) {
      if (chips(box).some((c) => norm(c) === norm(want))) {
        trace.push(`${want}: already chosen`);
        took = true;
        if (!multi) break;
        continue;
      }
      await dismissPopups();
      const input = pickerInput(box);
      if (!input) {
        trace.push("no search input");
        return false;
      }
      input.focus({ preventScroll: true });
      input.click();
      // The prompt opens a moment after the click, and keys typed before it
      // is open search nothing.
      if (!(await until(context.operation, () => !!popup()))) {
        trace.push(`${want}: prompt did not open`);
        continue;
      }
      typeInto(input, want);
      keydown(input, "Enter", 13);
      // A flat list (Walmart's Field of Study, 2026-12-03) takes its one
      // exact match on Enter: the list closes and the chip shows, with no
      // "Search Results" step.
      const committed = () => chips(boxOf(field) || box).some((c) => norm(c) === norm(want));
      if (!(await until(context.operation, () => committed() || searchSettled()))) {
        trace.push(`${want}: no search results`);
        continue;
      }
      if (committed()) {
        trace.push(`chose ${want}`);
        took = true;
        if (!multi) break;
        continue;
      }
      const found = results();
      const hit = matchOption(found, [want], resultText);
      trace.push(`${want}: results:${found.length}${hit ? "" : " none match"}`);
      if (!hit) {
        seen.push(...found.map(resultText));
        continue;
      }
      const chosen = resultText(hit);
      hit.click();
      const shown = await until(context.operation, () => chips(boxOf(field) || box).some((c) => norm(c) === norm(chosen)));
      trace.push(shown ? `chose ${chosen}` : `${chosen} not shown`);
      took = took || shown;
      if (shown && !multi) break;
    }
    await dismissPopups();
    // What the search offered when nothing matched: the model chooses among
    // it, with the person's answer as the hint (runtime/page-fill.js).
    if (!took && seen.length) field._seen = [...new Set(seen)];
    return took;
  }

  // A list or prompt left open would take the next field's keystrokes and
  // clicks. Workday closes one on Escape, and on a press outside it
  // (data-behavior-click-outside-close).
  const openPopup = () => popup() || [...document.querySelectorAll('ul[role="listbox"]')].find((ul) => !ul.closest(BOX)) || null;
  async function dismissPopups() {
    const open = openPopup();
    if (!open) return;
    keydown(document.activeElement && document.activeElement !== document.body ? document.activeElement : open, "Escape", 27);
    if (openPopup()) {
      const outside = document.getElementById("mainContent") || document.querySelector("main") || document.body;
      outside.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
      outside.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, cancelable: true }));
      outside.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
    }
    await until(context.operation, () => !openPopup());
  }

  // ---- dates ---------------------------------------------------------------------

  // A date is a group of spin buttons, one per part the question asks for:
  // the year alone (education's years attended), month and year (a job's
  // start and end), or month, day and year (the date signed). The order on
  // screen follows the locale (year before month on FIS's en-CA form), so
  // each part is written by its own section. Each takes its number through
  // the native setter and leaving the box: the date fields on FIS's form
  // read 2026-7 and 2025-5 after exactly that (report, 2026-10-11).
  const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
  const section = (box, part) => box.querySelector(`input[data-automation-id="dateSection${part}-input"]`);
  const DATE_PARTS = ["Month", "Day", "Year"];
  /** A profile date as people write it: "May 2026", "2022", "2022-08", "2026-12-01", "08/2022", "8/15/2022". */
  function parseDate(value) {
    const s = String(value || "").trim().toLowerCase();
    let m;
    if ((m = s.match(/^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?/))) return { Year: +m[1], Month: +m[2], Day: m[3] ? +m[3] : null };
    if ((m = s.match(/^(\d{1,2})\/(?:(\d{1,2})\/)?(\d{4})$/))) return { Year: +m[3], Month: +m[1], Day: m[2] ? +m[2] : null };
    const year = s.match(/\b(\d{4})\b/);
    if (!year) return null;
    const named = MONTHS.findIndex((name) => new RegExp(`\\b${name}`).test(s));
    const day = s.match(/\b(\d{1,2}),?\s+\d{4}\b/);
    return { Year: +year[1], Month: named >= 0 ? named + 1 : null, Day: named >= 0 && day ? +day[1] : null };
  }
  function dateValue(box) {
    const parts = DATE_PARTS.map((part) => [part, section(box, part)]).filter(([, input]) => input);
    if (!parts.length || parts.some(([, input]) => !/^\d+$/.test(input.value || ""))) return "";
    const by = Object.fromEntries(parts.map(([part, input]) => [part, input.value.padStart(part === "Year" ? 4 : 2, "0")]));
    return [by.Year, by.Month, by.Day].filter(Boolean).join("-");
  }
  async function fillDate(box, value, trace) {
    const date = parseDate(value);
    if (!date) {
      trace.push(`no date in "${value}"`);
      return false;
    }
    let ok = true;
    for (const part of DATE_PARTS) {
      const input = section(box, part);
      if (!input) continue;
      const n = date[part];
      if (!n) {
        trace.push(`no ${part.toLowerCase()} in "${value}"`);
        ok = false;
        continue;
      }
      input.focus({ preventScroll: true });
      setNative(input, String(n));
      await commitControl(input, context.operation);
      const took = Number(section(box, part)?.value) === n;
      trace.push(`${part.toLowerCase()} ${n}${took ? "" : " not taken"}`);
      ok = ok && took;
    }
    return ok;
  }

  // ---- filling ---------------------------------------------------------------------

  // A two-letter country is offered by its name too: a profile's "US" is
  // Workday's "United States of America" (one of two profiles on
  // 2026-12-01 held "US").
  const regionNames = new Intl.DisplayNames(["en"], { type: "region" });
  function wantsFor(value, fact) {
    const wants = alternatives(value);
    if (fact !== "country" && fact !== "phone_country") return wants;
    return wants.flatMap((w) => {
      if (!/^[a-z]{2}$/i.test(w)) return [w];
      try {
        const named = regionNames.of(w.toUpperCase());
        return named && named !== w.toUpperCase() ? [w, named] : [w];
      } catch {
        return [w];
      }
    });
  }

  async function fillBox(box, value, file, fact, trace, field) {
    const w = widgetOf(box);
    if (!w) {
      trace.push("no control");
      return false;
    }
    const wants = wantsFor(value, fact);
    switch (w.type) {
      case "file": {
        if (!file) return false;
        const dt = new DataTransfer();
        dt.items.add(file);
        w.ctl.files = dt.files;
        w.ctl.dispatchEvent(new Event("change", { bubbles: true }));
        // Taken when Workday lists the file under the drop zone.
        const took = await until(context.operation, () => uploadedNames(box).includes(file.name));
        trace.push(took ? `uploaded ${file.name}` : `${file.name} not listed`);
        return took;
      }
      case "date":
        return fillDate(box, wants[0] ?? "", trace);
      case "picker":
        return pickSearch(box, wants, isMulti(box, fact), trace, field);
      case "listbox":
        return pickListbox(w.ctl, wants, trace);
      case "checkgroup":
      case "radio": {
        // The disability boxes are one answer among three, so a box already
        // ticked for another answer is unticked.
        const inputs = choiceInputs(box);
        const hit = matchOption(inputs, wants, boxLabel);
        if (!hit) {
          trace.push(`options:${inputs.length}`, "no option matches");
          return false;
        }
        for (const other of inputs) if (other !== hit && isChecked(other) && other.type === "checkbox") other.click();
        if (!isChecked(hit)) hit.click();
        const took = await until(context.operation, () => isChecked(hit) && inputs.filter(isChecked).length === 1);
        trace.push(took ? `chose ${boxLabel(hit)}` : `${boxLabel(hit)} not ticked`);
        return took;
      }
      case "checkbox": {
        if (!wants.length || /^(no|false)$/i.test(wants[0])) return false;
        if (!isChecked(w.ctl)) w.ctl.click();
        const took = await until(context.operation, () => isChecked(w.ctl));
        trace.push(took ? "ticked" : "not ticked");
        return took;
      }
      default: {
        // The whole value: the server already took the first alternative
        // for a text box, and a role description may hold a "|" of its own.
        const text = String(value ?? "");
        if (!text.trim()) return false;
        w.ctl.focus({ preventScroll: true });
        setNative(w.ctl, text);
        await commitControl(w.ctl, context.operation);
        const took = (widgetOf(boxOf(field) || box)?.ctl.value ?? "") === text;
        trace.push(took ? "typed" : "not kept");
        return took;
      }
    }
  }

  async function fill(field, value, file) {
    await context.operation.checkpoint();
    const trace = (field._trace = []);
    if (field._person) {
      trace.push("left to the person");
      return false;
    }
    if (field.kind === "group") return fillGroup(field, trace);
    const box = boxOf(field);
    if (!box?.isConnected) {
      trace.push("not on the page");
      return false;
    }
    return fillBox(box, field.key === "linkedInAccount" ? linkedInUrl(value) : value, file, field.fact, trace, field);
  }

  // Workday's LinkedIn box refuses "https://linkedin.com/in/x/" as an
  // invalid URL and takes "https://www.linkedin.com/in/x" (Walmart,
  // 2026-12-03).
  function linkedInUrl(value) {
    const m = String(value || "").trim().match(/^(?:https?:\/\/)?(?:[a-z]{2,3}\.)?linkedin\.com\/(in|pub)\/([^/?#\s]+)/i);
    return m ? `https://www.linkedin.com/${m[1].toLowerCase()}/${m[2]}` : value;
  }

  // ---- filling a repeatable section --------------------------------------------------

  const sectionOf = (field) =>
    field._box?.isConnected ? field._box : document.querySelector(`[role="group"][aria-labelledby="${CSS.escape(field._section)}"]`);

  // An entry is the row it already names, else the first blank one, else
  // a new one; an entry already on the page is never added again.
  function entryFor(section, kind, row, claimed) {
    const [keyName, keyProp] = KEY_FIELD[kind];
    const free = entriesOf(section).filter((e) => !claimed.has(e));
    const keyOf = (e) => {
      const box = entryBox(e, keyName);
      return box ? norm(valueOf(box)) : "";
    };
    return free.find((e) => keyOf(e) && keyOf(e) === norm(row[keyProp])) || free.find((e) => !keyOf(e)) || null;
  }

  async function addEntry(section, trace) {
    const before = new Set(entriesOf(section));
    const add = addButtonOf(section);
    if (!add) {
      trace.push("no Add button");
      return null;
    }
    add.click();
    const added = await until(context.operation, () => entriesOf(section).some((e) => !before.has(e)));
    return added ? entriesOf(section).find((e) => !before.has(e)) : null;
  }

  async function fillEntryRow(entry, kind, row, trace, n) {
    let ok = true;
    for (const [name, prop] of ENTRY_FIELDS[kind]) {
      await context.operation.checkpoint();
      const value = row[prop];
      if (value == null || value === "" || value === false) continue;
      // A current job has no end; Workday drops the end date once the box
      // is ticked.
      if (name === "endDate" && kind === "experience" && row.current) continue;
      const box = entryBox(entry, name);
      if (!box) continue;
      if (valueOf(box)) {
        trace.push(`${kind} ${n} ${name}: kept`);
        continue;
      }
      const sub = [];
      // A profile row holds "A | B" alternatives. A listbox or picker
      // chooses among them; a text box takes the first, and a role
      // description is free text that may hold a "|" of its own.
      const typed = ["text", "long"].includes(widgetOf(box)?.type) && prop !== "description";
      const answer = value === true ? "Yes" : typed ? alternatives(String(value))[0] || "" : String(value);
      const took = await fillBox(box, answer, null, null, sub, { _box: box });
      trace.push(`${kind} ${n} ${name}: ${took ? "took" : "not taken"}${sub.length ? ` (${sub.join(", ")})` : ""}`);
      ok = ok && took;
    }
    return ok;
  }

  async function fillGroup(field, trace) {
    const kind = field.fact;
    const rows = rowsFor(kind);
    if (!rows.length) {
      trace.push(`no ${kind} in the profile`);
      return false;
    }
    let section = sectionOf(field);
    if (!section) {
      trace.push("section not on the page");
      return false;
    }
    const claimed = new Set();
    let ok = true;
    for (const [i, row] of rows.entries()) {
      await context.operation.checkpoint();
      section = sectionOf(field) || section;
      let entry = entryFor(section, kind, row, claimed);
      if (!entry) {
        entry = await addEntry(section, trace);
        if (!entry) {
          trace.push(`${kind} ${i + 1}: no entry appeared`);
          return false;
        }
        trace.push(`${kind} ${i + 1}: added`);
      }
      claimed.add(entry);
      ok = (await fillEntryRow(entry, kind, row, trace, i + 1)) && ok;
    }
    return ok;
  }

  // A section is answered when it has entries and none lacks a required
  // field: an entry Workday's own resume parsing left without its dates
  // (FIS, 2026-10-11) is not, so the fill completes it instead of keeping it.
  function groupCurrent(field) {
    const section = sectionOf(field);
    if (!section) return "";
    const entries = entriesOf(section);
    if (!entries.length) return "";
    const complete = (entry) =>
      [...entry.querySelectorAll(BOX)].every((box) => !isRequired(box) || !!valueOf(box));
    return entries.every(complete) ? `${entries.length} ${entries.length === 1 ? "entry" : "entries"}` : "";
  }

  // ---- the flow ------------------------------------------------------------------------

  // The footer's forward button is "Next" or "Save and Continue" on every
  // page but the Review page, where it is "Submit".
  const footerButtons = () =>
    [...document.querySelectorAll('[data-automation-id="pageFooterNextButton"], [data-automation-id="bottom-navigation-next-button"]')];
  const isSubmit = (button) => /\b(submit|send)\b/i.test(button.textContent || "");
  const nextButton = () => footerButtons().find((b) => !isSubmit(b)) || null;
  const submitButton = () => footerButtons().find(isSubmit) || null;

  // The messages the page shows for what it refused: one alert under each
  // field ("The field From is required and must have a value."), else the
  // list in the errors banner.
  const shown = (el) => !el.closest("[hidden]");
  function errors() {
    const alerts = [...document.querySelectorAll('[data-automation-id="inputAlert"]')].filter(shown).map((el) => textOf(el).replace(/^error:\s*/i, ""));
    const messages = alerts.length
      ? alerts
      : [...document.querySelectorAll('[data-automation-id="errorHeading"] li')].filter(shown).map((li) => {
          const hint = li.querySelector('[id^="hint"]');
          return textOf(hint || li);
        });
    return [...new Set(messages.filter(Boolean))];
  }

  // Workday's confirmations, each seen after a submission: the dialog with
  // its check mark, the headings it uses, the candidate home it lands on,
  // and the posting itself once the review page is gone.
  const CONFIRMATION = /^(application submitted|application sent|thank you for applying|your application has been)/i;
  function submitted() {
    if (document.querySelector('[role="dialog"] svg.wd-icon-check-circle, [data-automation-id="candidateHomeTaskModal"] svg.wd-accent-circle-checkmark')) return true;
    if (document.querySelector('[data-automation-id="CandidateHomePage"], [data-automation-id="candidate-home-app"], [data-automation-id="applicationsSectionHeading"]')) return true;
    if ([...document.querySelectorAll('h1, h2, h3, [role="alert"]')].some((h) => CONFIRMATION.test(textOf(h)))) return true;
    if ([...document.querySelectorAll(`${SIGN_IN} [data-automation-id="richText"]`)].some((t) => /successfully been submitted|application submitted/i.test(t.textContent || ""))) return true;
    return (
      !document.querySelector(REVIEW) &&
      [...document.querySelectorAll('script[type="application/ld+json"]')].some((s) => /"@type"\s*:\s*"JobPosting"/.test(s.textContent || ""))
    );
  }

  // The posting's Apply, then "Apply Manually" in the menu it opens.
  const applyButton = () =>
    document.querySelector('[data-automation-id="wd-popup-frame"] [data-automation-id="applyManually"]') ||
    document.querySelector('a[data-automation-id="adventureButton"], a[data-uxi-element-id="Apply_adventureButton"]');

  const ready = () => !document.querySelector(REVIEW) && (boxes().length > 0 || looseUploads().length > 0 || groupSections().length > 0);

  return {
    host: "workday",
    ready,
    read,
    fill,
    current,
    submitButton,
    nextButton,
    submitted,
    errors,
    applyButton,
  };
}
