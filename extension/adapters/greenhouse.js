import { commitControl, setNative, until } from "./dom";
import { alternatives } from "./alternatives";
// Hosted and embedded Greenhouse forms use the same field reader. The
// background worker fetches board questions because the page's content
// security policy blocks the boards API. API field names match DOM control
// ids and draft keys. The reader pairs API labels and options with those
// controls; react-select choices require a visible tab and pointer events.
/** @param {import("./types").AdapterContext} context */
export function createAdapter(context) {
  const FORM = "form#application-form";
  const clean = (s) => (s || "").replace(/\s+/g, " ").replace(/\s*\*$/, "").trim();

  // The board and job the page is for, from either url shape.
  function posting() {
    const u = new URL(location.href);
    const m = u.pathname.match(/^\/([^/]+)\/jobs\/(\d+)/);
    if (m) return { board: m[1], id: m[2] };
    if (u.pathname.startsWith("/embed/job_app") && u.searchParams.get("for") && u.searchParams.get("token")) {
      return { board: u.searchParams.get("for"), id: u.searchParams.get("token") };
    }
    return null;
  }
  // One boards API serves every board, the EU ones included: there is no
  // boards-api.eu.greenhouse.io (no DNS record, 2026-12-02), and asking it
  // left every EU form without its questions. StubHub's form then lost its
  // resume (its file input's own label reads "Attach") and its race.
  const API = "https://boards-api.greenhouse.io";

  // These carry the file; the text twins and the cover letter are not ours.
  const SKIP = new Set(["resume_text", "cover_letter", "cover_letter_text", "latitude", "longitude"]);

  // The API's name for the location question is "location"; the page's
  // control is "candidate-location".
  const ALIAS = { location: "candidate-location" };
  // The widget is read off the page, never assumed from the name: a "[]"
  // multi-value question is a row of checkboxes on one form and a
  // react-select whose input carries the name as its id on another
  // (Bloomreach's "Where did you hear about us?", report 6).
  function control(name) {
    if (name.endsWith("[]")) {
      return document.getElementById(name) || document.querySelector(`${FORM} input[name="${CSS.escape(name)}"]`);
    }
    return (
      document.getElementById(name) ||
      (ALIAS[name] && document.getElementById(ALIAS[name])) ||
      document.querySelector(`${FORM} [name="${CSS.escape(name)}"]`)
    );
  }
  const shellOf = (ctl) => ctl.closest(".select-shell") || ctl.closest('[class*="select__control"]')?.parentElement;
  const isReactSelect = (ctl) => !!ctl && /select__input/.test(ctl.className);

  let cached = null;
  async function questions() {
    const p = posting();
    if (!p) return [];
    const key = `${p.board}/${p.id}`;
    if (cached && cached.key === key) return cached.list;
    // Through the background worker: the page's content security policy
    // does not list the boards API, so a fetch from here is refused.
    const res = await context.getPublicJson(`${API}/v1/boards/${p.board}/jobs/${p.id}?questions=true`);
    await context.operation.checkpoint();
    if (!res || !res.ok) return [];
    const j = res.json;
    const list = [];
    const groups = [...(j.questions || []), ...(j.location_questions || [])];
    for (const section of j.compliance || []) groups.push(...(section.questions || []));
    for (const q of groups) {
      for (const f of q.fields || []) {
        if (SKIP.has(f.name) || f.type === "input_hidden") continue;
        list.push({ name: f.name, label: clean(q.label), required: !!q.required, type: f.type, values: (f.values || []).map((v) => v.label) });
      }
    }
    // The employer's own self-identification questions (gender identity,
    // transgender, orientation, race, veteran, disability, first generation
    // on Gusto's form, report 5). They have no field name on the page, so
    // the control is found by the question's label.
    for (const q of (j.demographic_questions && j.demographic_questions.questions) || []) {
      const options = (q.answer_options || []).filter((o) => !o.free_form).map((o) => clean(o.label));
      list.push({ name: `demographic_${q.id}`, label: clean(q.label), required: !!q.required, type: q.type, values: options, byLabel: true });
    }
    cached = { key, list };
    return list;
  }

  // The page is the form. Every labelled control on it is a field, in page
  // order; the API's list adds the label, the required flag and the option
  // list for the ones it knows about, and the demographic block is matched
  // by label text since the page gives it no names. A control the API never
  // lists (Country beside the location search, "Are you Hispanic/Latino?"
  // in the EEO block, Bloomreach 2026-09-08) is a field all the same, with
  // its kind read off the widget and its options learned by the fill.
  const same = (a, b) => {
    const x = clean(a).toLowerCase();
    const y = clean(b).toLowerCase();
    return !!x && !!y && (x === y || x.startsWith(y.slice(0, 60)) || y.startsWith(x.slice(0, 60)));
  };
  const isMulti = (ctl) => !!shellOf(ctl)?.querySelector('[class*="value-container--is-multi"]');
  function widgetKind(ctl) {
    if (ctl.type === "file") return "file";
    if (ctl.tagName === "TEXTAREA") return "long";
    if (isReactSelect(ctl)) return isMulti(ctl) ? "multiselect" : "select";
    if (ctl.tagName === "SELECT") return "select";
    if (ctl.type === "checkbox") return "multiselect";
    if (ctl.type === "radio") return "select";
    if (ctl.type === "number") return "number";
    return "text";
  }

  async function read() {
    await context.operation.checkpoint();
    const api = await questions();
    const byName = new Map(api.filter((f) => !f.byLabel).map((f) => [f.name, f]));
    const byLabel = api.filter((f) => f.byLabel);
    const out = [];
    const seen = new Set();
    // A file question is its upload group, which names it: the group is
    // labelled by upload-label-<name> ("Resume/CV") and says whether it is
    // required. The file input inside has a label of its own, the "Attach"
    // button, which is not the question.
    for (const group of document.querySelectorAll(`${FORM} [aria-labelledby^="upload-label-"]`)) {
      const key = group.getAttribute("aria-labelledby").slice("upload-label-".length);
      const input = group.querySelector('input[type="file"]');
      if (input) seen.add(input);
      const f = byName.get(key);
      out.push({
        key,
        label: f ? f.label : clean(document.getElementById(`upload-label-${key}`)?.innerText),
        kind: "file",
        required: f ? f.required : group.getAttribute("aria-required") === "true",
        options: [],
        _ctl: input,
        _box: group,
      });
    }
    for (const lab of document.querySelectorAll(`${FORM} label[for]`)) {
      const ctl = document.getElementById(lab.getAttribute("for"));
      if (!ctl || ctl.type === "hidden" || ctl.type === "file") continue;
      // A row of boxes shares a name and is one field.
      const groupKey = ctl.type === "checkbox" || ctl.type === "radio" ? ctl.name : null;
      if (seen.has(ctl) || (groupKey && seen.has(groupKey))) continue;
      seen.add(ctl);
      if (groupKey) seen.add(groupKey);
      const text = clean(lab.innerText);
      const name = ctl.id === ALIAS.location ? "location" : groupKey || ctl.id;
      const f = byName.get(name) || byLabel.find((q) => same(q.label, text));
      if (f && SKIP.has(f.name)) continue;
      const kind = widgetKind(ctl);
      const listed = f && f.values.length ? f.values : null;
      const options = listed || (groupKey ? boxes(groupKey).map(boxLabel) : isReactSelect(ctl) && name !== "location" ? await menuTexts(ctl) : []);
      out.push({
        key: f ? f.name : name,
        label: f ? f.label : text,
        kind,
        required: f ? f.required : /\*\s*$/.test(lab.innerText) || ctl.required,
        options: kind === "select" || kind === "multiselect" ? options : [],
        _ctl: ctl,
      });
    }
    // What the API lists and the page shows without a label.
    for (const f of api) {
      if (f.byLabel || SKIP.has(f.name) || out.some((o) => o.key === f.name)) continue;
      const ctl = control(f.name);
      if (!ctl || seen.has(ctl)) continue;
      seen.add(ctl);
      const kind = widgetKind(ctl);
      out.push({ key: f.name, label: f.label, kind, required: f.required, options: kind === "select" || kind === "multiselect" ? f.values : [], _ctl: ctl });
    }
    // In page order: the upload groups were read first.
    const at = (o) => o._box || o._ctl;
    return out.sort((a, b) => (at(a).compareDocumentPosition(at(b)) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
  }

  const boxes = (name) => [...document.querySelectorAll(`${FORM} input[name="${CSS.escape(name)}"]`)].filter((b) => b.type === "checkbox" || b.type === "radio");
  const boxLabel = (box) => clean(document.querySelector(`label[for="${CSS.escape(box.id)}"]`)?.innerText);

  // Once a file uploads, Greenhouse replaces the file input with the file's
  // name and a Remove button inside the same labelled group.
  const uploadGroup = (name) => document.querySelector(`${FORM} [aria-labelledby="upload-label-${CSS.escape(name)}"]`);
  const uploadedName = (name) => uploadGroup(name)?.querySelector(".file-upload__filename p")?.innerText.trim() || "";

  function current(field) {
    const ctl = field._ctl;
    if (field.kind === "file" && !ctl?.files?.length) return uploadedName(field.key);
    if (!ctl) return "";
    if (ctl.type === "file") return ctl.files[0].name;
    if (isReactSelect(ctl)) {
      const shell = shellOf(ctl);
      const chips = shell ? [...shell.querySelectorAll('[class*="select__multi-value__label"]')].map((c) => c.innerText.trim()) : [];
      if (chips.length) return chips.join(" | ");
      return shell?.querySelector('[class*="select__single-value"]')?.innerText.trim() || "";
    }
    if (ctl.type === "checkbox" || ctl.type === "radio") return boxes(field.key).filter((b) => b.checked).map(boxLabel).join(" | ");
    return ctl.value || "";
  }

  // Open the menu, wait for its options, click the one that matches.
  //
  // On the Yext form, 2026-09-08, a visible tab left every react-select
  // closed to a mousedown on the control, a focus event, ArrowDown and
  // typing (report 3). The sequence that works on these widgets goes on
  // the value box: a focus event, mousedown, mouseup, click, and up to
  // eight seconds of patience for the menu; that sequence goes first. The
  // menu's options carry ids of the form react-select-<input id>-option-N,
  // so they are found by id anywhere in the document, portal or not. The
  // trace of every attempt rides on the field into the page report.
  const keydown = (el, key, keyCode) =>
    el.dispatchEvent(new KeyboardEvent("keydown", { key, code: key, keyCode, which: keyCode, bubbles: true, cancelable: true }));
  const gesture = (el) => {
    const t = { bubbles: true, cancelable: true };
    el.dispatchEvent(new FocusEvent("focus", t));
    el.dispatchEvent(new MouseEvent("mousedown", t));
    el.dispatchEvent(new MouseEvent("mouseup", t));
    el.click();
  };

  const optionsOf = (ctl, shell) => [
    ...document.querySelectorAll(`[id^="react-select-${CSS.escape(ctl.id)}-option-"], [class*="select__option"]`),
  ].filter((o) => shell.contains(o) || o.id.startsWith(`react-select-${ctl.id}-option-`));
  const searchLoading = (shell) =>
    !!shell.querySelector('[class*="loading-indicator"]') ||
    [...document.querySelectorAll('[class*="select__menu-notice"]')].some((n) => /loading/i.test(n.innerText));
  // A search result must name the place; "NY" typed into the world's places
  // brought Nyala, Sudan (Gusto, 2026-09-08). The result that also carries
  // the state or country the person gave comes first.
  function placeHit(opts, wants, want) {
    const low = want.toLowerCase();
    const texts = opts.map((o) => o.innerText.trim().toLowerCase());
    const parts = wants.map((w) => w.toLowerCase()).flatMap((w) => w.split(",").map((s) => s.trim())).filter((s) => s && s !== low);
    // The place itself: the first part of the fullest alternative.
    const place = (wants[0] || "").split(",")[0].trim().toLowerCase();
    return opts.find((o, i) => texts[i] === low) ||
      opts.find((o, i) => texts[i].includes(place) && parts.some((part) => texts[i].includes(part))) ||
      opts.find((o, i) => texts[i].includes(place));
  }

  // The location question (job-boards bundle, component za, read
  // 2026-11-29). Typing sets react-select's text, and a debounced geocoder
  // search (api-geocode-earth-proxy, layers=locality) starts a moment later
  // and shows the loading indicator until its places arrive. Until then the
  // menu still lists the last search's places. react-select shows only the
  // places whose name contains the typed text, so "Jersey City, NJ, United
  // States" lists none of the "Jersey City, New Jersey, United States" it
  // found, and the next alternative is tried. Choosing a place resolves it
  // and shows its name as the field's value, which is the answer.
  async function pickLocation(field, ctl, value) {
    const shell = shellOf(ctl);
    const trace = [];
    field._trace = trace;
    if (!shell) {
      trace.push("no shell");
      return false;
    }
    const valueBox = shell.querySelector('[class*="select__value-container"]') || shell.querySelector(".select__control") || shell;
    const wants = alternatives(value);
    for (const want of wants) {
      let searching = false;
      const observer = new MutationObserver(() => { searching ||= searchLoading(shell); });
      observer.observe(shell, { subtree: true, childList: true });
      try {
        // A press on the control toggles react-select's menu, so it is
        // pressed only to open a closed one; typing reopens it as well.
        if (ctl.getAttribute("aria-expanded") !== "true") gesture(valueBox);
        ctl.focus();
        setNative(ctl, want);
        const searched = await until(context.operation, () => searching && !searchLoading(shell));
        trace.push(`${want}: ${searched ? "searched" : "no search"}`);
        if (!searched) continue;
      } finally {
        observer.disconnect();
      }
      const opts = optionsOf(ctl, shell);
      const hit = placeHit(opts, wants, want);
      trace.push(`options:${opts.length}${hit ? "" : " none match"}`);
      if (!hit) continue;
      const chosen = hit.innerText.trim();
      gesture(hit);
      const took = await until(context.operation, () => current({ _ctl: ctl, kind: "select" }) === chosen);
      trace.push(took ? "chosen" : "choice not shown");
      return took;
    }
    keydown(ctl, "Escape", 27);
    return false;
  }

  // A select is opened, read and answered the one way its widget takes.
  //
  // Greenhouse's selects open on a press of the value box, its mousedown
  // and then its mouseup. On StubHub's form (2026-12-02) that pair opened
  // all four selects tried, and nothing short of it opened any: a click, a
  // focus and mousedown, a mousedown on the control or its arrow, ArrowDown.
  // An open menu either lists its options or shows a notice asking for
  // text; only the second is typed into. An option is taken by a click.
  // Each step waits for what the page shows, and the trace of what it
  // showed rides on the field into the page report.
  const valueBoxOf = (shell) => shell.querySelector('[class*="select__value-container"]') || shell.querySelector('[class*="select__control"]') || shell;
  const isOpen = (ctl) => ctl.getAttribute("aria-expanded") === "true";
  const notice = () => !!document.querySelector('[class*="select__menu-notice"]');
  async function openMenu(ctl, shell) {
    if (isOpen(ctl)) return true;
    const box = valueBoxOf(shell);
    const press = { bubbles: true, cancelable: true, button: 0 };
    box.dispatchEvent(new MouseEvent("mousedown", press));
    box.dispatchEvent(new MouseEvent("mouseup", press));
    return until(context.operation, () => isOpen(ctl));
  }
  async function closeMenu(ctl) {
    if (isOpen(ctl)) keydown(ctl, "Escape", 27);
    ctl.blur();
    await until(context.operation, () => !isOpen(ctl));
  }
  // The options an open menu settles on: its list, or none with a notice.
  async function settled(ctl, shell) {
    await until(context.operation, () => !searchLoading(shell) && (optionsOf(ctl, shell).length > 0 || notice()));
    return optionsOf(ctl, shell);
  }
  // The texts a select offers, read by opening it, for a select the API does
  // not list (the phone's country, "Are you Hispanic/Latino?", race).
  async function menuTexts(ctl) {
    const shell = shellOf(ctl);
    if (!shell || !(await openMenu(ctl, shell))) return [];
    const texts = (await settled(ctl, shell)).map((o) => clean(o.innerText));
    await closeMenu(ctl);
    return texts;
  }
  // The first alternative the options name exactly, else the first an
  // option begins with, case aside.
  function matchOption(opts, wants) {
    const texts = opts.map((o) => clean(o.innerText).toLowerCase());
    for (const want of wants) {
      const i = texts.indexOf(want.toLowerCase());
      if (i >= 0) return opts[i];
    }
    for (const want of wants) {
      const i = texts.findIndex((t) => t.startsWith(want.toLowerCase()));
      if (i >= 0) return opts[i];
    }
    return null;
  }

  async function pickReactSelect(field, ctl, value) {
    const shell = shellOf(ctl);
    const trace = (field._trace = []);
    if (!shell) {
      trace.push("no shell");
      return false;
    }
    const wants = alternatives(value);
    if (!(await openMenu(ctl, shell))) {
      trace.push("did not open");
      return false;
    }
    let opts = await settled(ctl, shell);
    trace.push(`options:${opts.length}`);
    let hit = matchOption(opts, wants);
    // A menu that lists nothing until it is given text is searched, one
    // alternative at a time.
    for (const want of opts.length ? [] : wants) {
      setNative(ctl, want);
      opts = await settled(ctl, shell);
      trace.push(`${want}: ${opts.length}`);
      hit = matchOption(opts, wants);
      if (hit) break;
    }
    if (!hit) {
      trace.push("no option matches");
      await closeMenu(ctl);
      return false;
    }
    const chosen = clean(hit.innerText);
    hit.click();
    const took = await until(context.operation, () => current({ _ctl: ctl, kind: "select" }).split(" | ").includes(chosen));
    trace.push(took ? `chose ${chosen}` : `${chosen} not taken`);
    return took;
  }

  // Filled by the widget on the page, never by the field's kind: the kind
  // says what shape of answer to give, the widget says how to put it in.
  // The same kind renders differently form to form (a multi-value question
  // is checkboxes on one and a react-select with chips on another).

  async function fill(field, value, file) {
    await context.operation.checkpoint();
    if (field.kind === "file") {
      // The input is replaced once a file is in, so it is found in its group.
      const input = field._ctl?.isConnected ? field._ctl : field._box?.querySelector('input[type="file"]');
      if (!file || !input) return false;
      const dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
      input.dispatchEvent(new Event("change", { bubbles: true }));
      // Taken when Greenhouse shows the file's name in the group.
      return until(context.operation, () => uploadedName(field.key) === file.name);
    }
    const ctl = field._ctl;
    if (!ctl || !ctl.isConnected) return false;
    if (field.key === "location" && isReactSelect(ctl)) return pickLocation(field, ctl, value);
    if (isReactSelect(ctl)) {
      if (!isMulti(ctl)) return pickReactSelect(field, ctl, value);
      // Several values: each is picked from the menu and shows as a chip.
      let took = false;
      const have = current(field).toLowerCase().split(" | ");
      for (const part of alternatives(value)) {
        if (have.includes(part.toLowerCase())) continue;
        took = (await pickReactSelect(field, ctl, part)) || took;
      }
      return took;
    }
    if (ctl.type === "checkbox" || ctl.type === "radio") {
      let took = false;
      for (const part of alternatives(value).map((s) => s.toLowerCase())) {
        const box = boxes(field.key).find((b) => boxLabel(b).toLowerCase() === part);
        if (box && !box.checked) {
          box.click();
          took = true;
          if (box.type === "radio") break;
        }
      }
      return took;
    }
    if (ctl.tagName === "SELECT") {
      const want = String(value ?? "").trim().toLowerCase();
      const opt = [...ctl.options].find((o) => o.text.trim().toLowerCase() === want);
      if (!opt) return false;
      ctl.value = opt.value;
      ctl.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    }
    ctl.focus();
    setNative(ctl, value);
    await commitControl(ctl, context.operation);
    return true;
  }

  const submitButton = () => document.querySelector(`${FORM} button[type=submit]`);
  // The confirmation Greenhouse shows in place of the form. A received
  // application lands on <job>/confirmation with a .confirmation block whose
  // words are the employer's own: Avante's read "Thanks for applying to
  // Avante!" (report 157, 2026-11-29), which the wording check missed.
  const submitted = () =>
    !document.querySelector(FORM)?.getClientRects().length &&
    (/\/confirmation\/?$/.test(location.pathname) ||
      !!document.querySelector(".confirmation__content, main .confirmation") ||
      /thanks? (you )?for applying|application has been submitted|application received/i.test(document.body.innerText));

  // The messages Greenhouse shows under refused fields (StubHub, 2026-12-02:
  // "Email is required." in #email-error after a submit without it).
  const errors = () =>
    [...document.querySelectorAll(`${FORM} [id$="-error"], ${FORM} .helper-text--error`)]
      .filter((e) => e.getClientRects().length)
      .map((e) => clean(e.innerText))
      .filter(Boolean);

  return {
    host: "greenhouse",
    errors,
    ready: () => !!document.querySelector(FORM) && !!posting(),
    read,
    fill,
    current,
    submitButton,
    submitted,
  };
}
