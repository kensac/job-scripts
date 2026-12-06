// The form table format: one tracking system's application form, written
// from that system's live public form and read by adapters/table.js. A
// system whose form sits behind a sign-in starts from a one-time baseline
// carried over from the earlier extension tables, and is fixed from its
// live form like any other.
//
// A table says where the reader runs and which controls hold which profile
// facts. Everything about HOW a control is filled (typed, chosen, checked,
// uploaded, picked from a list) the reader decides from the control itself,
// so a table holds selectors and the facts they take, never fill methods.
//
// Selectors are CSS. ` >>> ` steps into the shadow root of what the part
// before it matched, for forms built from web components. `:has-text("…")`
// matches an element whose text holds the words given (case and runs of
// white space aside), for a control a form names only by its words; it may
// stand anywhere a pseudo-class may, inside :has(), :not() and :is() too.
//
//   system     the adapter id: lowercase, the name the queue and the
//              server's adapter switches use
//   label      how the system is named to a person
//   pages      url globs (`*` is any run of characters) the reader runs on
//   skip       url globs inside `pages` that hold no form
//   marks      groups of selectors; a page whose every selector in any one
//              group matches carries this system's form on a host of its own
//   form       the form's root; every other selector is read inside it
//   open       a control that reveals the form on the same page; never
//              Submit, and never a link to another url, which ends the fill
//   apply      the posting page's button to the form, which may be a link
//              to another url: offered to the person, never pressed by a fill
//   facts      [{fact, control, picker, shown, busy, confirm, empty}]: the control that takes a
//              profile fact; a fact may take more than one control (an email
//              and its confirmation); `shown` is where the page shows the
//              value when the control does not (a drop zone that lists the
//              file it took and empties its input); `busy` is what the page
//              shows while it is still reading a file it took (a resume
//              read into the form), which the fill waits out; `confirm` is
//              a button the page shows once the control has a file, which
//              the fill presses before the page takes it (a consent to its
//              privacy statement); `empty` is {text}, the words (one
//              or a list) a box the page draws with a value shows while it
//              holds no answer (a salary box that opens on "$ 0"). A fact
//              answered by
//              picking one of several radio or checkbox inputs names them
//              as `choices` instead of a control, with `choice_label` as
//              for a question
//   entries    [{fact, list, add, save, fields}]: a repeated section filled
//              one profile row (education, experience) per entry. `list`
//              matches one element per entry; `add` makes a new one; `save`
//              closes an entry editor; `fields` maps a row key (school,
//              degree, field, gpa, company, title, location, description,
//              start, end, current) to a selector, or to {control, date,
//              picker, shown} where date is a format such as "MM/YYYY" and
//              `shown` is where the entry shows the value when the control
//              does not (a list that empties its box once it takes a pick),
//              or to a list of these when the value takes more than one
//              control (a month list and a year box)
//   questions  [{box, label, control, choices, choice_label, picker,
//              required}]: one element per custom question (`box`), its
//              label, its control or its radio and checkbox inputs, and the
//              label of one choice (relative to the choice input; without
//              one, the choice's own aria-label or label attribute);
//              `required` is a selector, inside the box or naming the box
//              itself, that is there when the page asks for an answer
//   picker     {option, label, search, chosen, empty}: a control whose value is
//              picked from a list that opens on it. `option` is an option
//              of the open list, anywhere on the page; `label` its text,
//              relative to the option (without one, the option's own text);
//              `search` types the value first, for a list that offers what
//              matches the typed text; `chosen` is there, relative to an
//              option, when that option is the one picked, for a control
//              that does not show its value as text; `empty` is there,
//              relative to the control, while nothing is picked (a
//              button showing its "-Select-" placeholder), or {text}, the
//              placeholder's words when nothing marks it, and then the
//              text the page first drew the button with is its preset, not
//              an answer; `keyboard` opens a list a script's click does
//              not open with Enter. A selector relative to
//              an element may begin with `>>> `, its own shadow root
//   next       the button that goes on to the form's next page
//   submit     the form's own submit button
//   done       what a submitted application shows: selectors, or {text};
//              without it the panel reads the page for the thank-you words
//              every tracking system uses
//   blank      the options of a list that mean no answer, its placeholder
//              ("-- No answer --"): never read as the person's answer,
//              never offered, and chosen only when nothing else names the
//              value (a fill that declines)

/** The entry row keys a table may map, as ProfileRow names them. */
export const ROW_KEYS = new Set(["school", "degree", "field", "gpa", "company", "title", "location", "description", "start", "end", "current"]);

const DATE_TOKENS = /^(MMMM|MMM|MM|M|DD|D|YYYY|YY|[\s/.,-])+$/;

const isText = (v) => typeof v === "string" && v.trim().length > 0;
const isTexts = (v) => Array.isArray(v) && v.length > 0 && v.every(isText);

/** The problems with a table, empty when it is one the reader can run. */
export function tableProblems(table) {
  const out = [];
  const need = (ok, what) => {
    if (!ok) out.push(what);
  };
  if (!table || typeof table !== "object" || Array.isArray(table)) return ["a table is an object"];
  const known = new Set(["system", "label", "pages", "skip", "marks", "form", "open", "apply", "facts", "entries", "questions", "next", "submit", "done", "blank"]);
  for (const key of Object.keys(table)) need(known.has(key), `unknown key ${key}`);
  need(typeof table.system === "string" && /^[a-z0-9]+$/.test(table.system), "system is a lowercase id");
  need(isText(table.label), "label is text");
  need(isTexts(table.pages) && table.pages.every((p) => p.startsWith("https://")), "pages are https:// globs");
  need(table.skip === undefined || isTexts(table.skip), "skip is a list of globs");
  need(table.marks === undefined || (Array.isArray(table.marks) && table.marks.every(isTexts)), "marks are groups of selectors");
  for (const key of ["form", "open", "apply", "next", "submit", "blank"]) need(table[key] === undefined || isText(table[key]), `${key} is a selector`);
  need(table.done === undefined || (Array.isArray(table.done) && table.done.length > 0 && table.done.every((d) => isText(d) || isText(d?.text))), "done names what a submitted application shows");
  const only = (object, keys, what) => {
    for (const key of Object.keys(object && typeof object === "object" ? object : {})) need(keys.includes(key), `unknown key ${key} in ${what}`);
  };
  const picker = (p, what) => {
    if (p === undefined) return;
    only(p, ["option", "label", "search", "chosen", "empty", "keyboard"], `${what} picker`);
    need(isText(p?.option) && (p.label === undefined || isText(p.label)) && (p.chosen === undefined || isText(p.chosen)) && (p.empty === undefined || isText(p.empty) || (isText(p.empty?.text) && Object.keys(p.empty).length === 1)) && (p.keyboard === undefined || typeof p.keyboard === "boolean") && (p.search === undefined || typeof p.search === "boolean"), `${what} picker names its option`);
  };
  need(Array.isArray(table.facts), "facts is a list");
  for (const f of table.facts || []) only(f, ["fact", "control", "choices", "choice_label", "picker", "shown", "busy", "confirm", "empty"], `fact ${f?.fact}`);
  for (const f of table.facts || []) need(f?.empty === undefined || (!f.picker && !f.choices && Object.keys(f.empty || {}).length === 1 && (isText(f.empty?.text) || isTexts(f.empty?.text))), `fact ${f?.fact} empty is {text} for a box`);
  for (const f of table.facts || []) need(f?.choice_label === undefined || (isText(f.choice_label) && isText(f.choices)), `fact ${f?.fact} choice_label names a choice's label`);
  for (const f of table.facts || []) need(f?.shown === undefined || isText(f.shown), `fact ${f?.fact} shown is a selector`);
  for (const f of table.facts || []) need(f?.busy === undefined || isText(f.busy), `fact ${f?.fact} busy is a selector`);
  for (const f of table.facts || []) need(f?.confirm === undefined || isText(f.confirm), `fact ${f?.fact} confirm is a selector`);
  for (const f of table.facts || []) picker(f?.picker, `fact ${f?.fact}`);
  for (const e of table.entries || []) only(e, ["fact", "list", "add", "save", "fields"], `entries ${e?.fact}`);
  for (const e of table.entries || []) {
    for (const spec of Object.values(e?.fields || {}).flat()) {
      if (typeof spec !== "object") continue;
      only(spec, ["control", "date", "picker", "shown"], `${e?.fact} field`);
      need(spec?.shown === undefined || isText(spec.shown), `${e?.fact} field shown is a selector`);
      picker(spec?.picker, `${e?.fact} field`);
    }
  }
  for (const q of table.questions || []) only(q, ["box", "label", "control", "choices", "choice_label", "picker", "required"], "a question");
  for (const q of table.questions || []) picker(q?.picker, "a question");
  for (const f of table.facts || []) need(isText(f?.fact) && /^[a-z][a-z0-9_]*$/.test(f.fact) && isText(f?.control) !== isText(f?.choices), `fact ${JSON.stringify(f?.fact)} has a fact and a control or choices`);
  for (const f of table.facts || []) need(!(f?.choices && f?.picker), `fact ${f?.fact} choices take no picker`);
  for (const e of table.entries || []) {
    need(e?.fact === "education" || e?.fact === "experience", "an entry section is education or experience");
    need(isText(e?.list) && isText(e?.add), `${e?.fact} has a list and an add control`);
    need(e?.save === undefined || isText(e.save), `${e?.fact} save is a selector`);
    for (const [key, specs] of Object.entries(e?.fields || {})) {
      need(ROW_KEYS.has(key), `${e?.fact} field ${key} is a profile row key`);
      const list = Array.isArray(specs) ? specs : [specs];
      need(list.length > 0 && list.every((spec) => isText(spec) || (isText(spec?.control) && (spec.date === undefined || DATE_TOKENS.test(spec.date)))), `${e?.fact} field ${key} is a selector or {control, date}, or a list of them`);
    }
  }
  for (const q of table.questions || []) {
    need(isText(q?.box) && isText(q?.label), "a question has a box and a label");
    need(isText(q?.control) || isText(q?.choices), "a question has a control or choices");
    need(q?.choice_label === undefined || isText(q.choice_label), "choice_label is a selector");
  }
  return out;
}
