// Selectors as form tables write them: CSS, where ` >>> ` steps into the
// shadow root of what the part before it matched, and `:has-text("…")`
// matches an element whose text holds the words given, ignoring case and
// runs of white space. Shared by the table reader and the page detector, so
// a mark matches on the employer's page exactly as the reader would match
// it.

// An open shadow root is on the element; a closed one only an extension can reach.
function shadowOf(el) {
  try {
    return el.shadowRoot || globalThis.chrome?.dom?.openOrClosedShadowRoot?.(el) || null;
  } catch (_) {
    return null;
  }
}

/**
 * Every element a selector matches under root, stepping into shadow roots at ` >>> `.
 * @param {string} selector
 * @param {ParentNode} [root]
 * @returns {Element[]}
 */
export function selectAll(selector, root = document) {
  // A selector that starts with `>>> ` steps into the root's own shadow root.
  const own = selector.startsWith(">>> ");
  /** @type {any[]} */
  let scopes = own ? [shadowOf(root)].filter(Boolean) : [root];
  for (const [i, part] of (own ? selector.slice(4) : selector).split(" >>> ").entries()) {
    const found = [];
    for (const scope of scopes) {
      const within = i === 0 ? scope : shadowOf(scope);
      if (!within) continue;
      try {
        found.push(...(needsReader(part) ? queryWithText(part, within) : within.querySelectorAll(part)));
      } catch (_) {
        // A selector the page's engine rejects matches nothing.
      }
    }
    scopes = found;
  }
  return [...new Set(scopes)];
}

/** Whether a selector is one selectAll can read: a part the engine or the text matcher rejects is not. */
export function selectorProblem(selector, doc = globalThis.document) {
  const own = selector.startsWith(">>> ");
  for (const part of (own ? selector.slice(4) : selector).split(" >>> ")) {
    try {
      if (needsReader(part)) for (const complex of parseList(part)) for (const c of complex.compounds) checkCompound(c, doc);
      else doc.createDocumentFragment().querySelector(part);
    } catch (e) {
      return `${part}: ${e instanceof Error ? e.message : String(e)}`;
    }
  }
  return null;
}

// ---- :has-text ---------------------------------------------------------------
// The engine has no text selector, and takes no :has() inside another, so a
// selector that uses either is read here: split into compound selectors and
// the combinators between them, each compound's plain CSS left to the engine
// (el.matches) and its text, and any :has(), :not() or :is() whose argument
// holds text or a :has(), checked by hand. Any other selector never comes
// here.

/** Whether the engine cannot read a selector alone: it holds text, or a :has() inside a :has(). */
function needsReader(selector) {
  if (selector.includes(":has-text(")) return true;
  let quote = "";
  const open = [];
  for (let i = 0; i < selector.length; i++) {
    const ch = selector[i];
    if (quote) {
      if (ch === "\\") i++;
      else if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") quote = ch;
    else if (ch === "(") {
      const has = selector.slice(Math.max(0, i - 4), i) === ":has";
      if (has && open.includes(true)) return true;
      open.push(has);
    } else if (ch === ")") open.pop();
  }
  return false;
}

const norm = (s) => String(s ?? "").replace(/\s+/g, " ").trim().toLowerCase();

// Split at `sep` characters outside strings, brackets and parentheses.
function splitTop(s, test) {
  const out = [];
  let depth = 0;
  let quote = "";
  let start = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (quote) {
      if (ch === "\\") i++;
      else if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") quote = ch;
    else if (ch === "(" || ch === "[") depth++;
    else if (ch === ")" || ch === "]") depth--;
    else if (depth === 0) {
      const n = test(s, i);
      if (n) {
        out.push({ text: s.slice(start, i), sep: s.slice(i, i + n) });
        start = i + n;
        i += n - 1;
      }
    }
  }
  out.push({ text: s.slice(start), sep: "" });
  return out;
}

// The end of a parenthesised argument that opens at `open`.
function closing(s, open) {
  let depth = 0;
  let quote = "";
  for (let i = open; i < s.length; i++) {
    const ch = s[i];
    if (quote) {
      if (ch === "\\") i++;
      else if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") quote = ch;
    else if (ch === "(") depth++;
    else if (ch === ")" && --depth === 0) return i;
  }
  throw new SyntaxError(`unclosed ( in ${s}`);
}

const unquote = (s) => {
  const t = s.trim();
  if (!/^(["']).*\1$/s.test(t)) throw new SyntaxError(`:has-text takes a quoted string: ${s}`);
  return t.slice(1, -1).replace(/\\(.)/g, "$1");
};

/** A selector list, as complex selectors of compounds and the combinators between them. */
function parseList(list, relative = false) {
  return splitTop(list, (s, i) => (s[i] === "," ? 1 : 0)).map(({ text }) => parseComplex(text.trim(), relative));
}

function parseComplex(text, relative) {
  // Combinators: `>`, `~`, `+`, or white space between compounds.
  const compounds = [];
  const combinators = [];
  let lead = " ";
  let rest = text;
  if (relative && /^[>~+]/.test(rest)) {
    lead = rest[0];
    rest = rest.slice(1).trim();
  }
  let pending = lead;
  for (const { text: piece, sep } of splitTop(rest, (s, i) => {
    const m = /^\s*[>~+]\s*|^\s+/.exec(s.slice(i));
    return m ? m[0].length : 0;
  })) {
    if (piece) {
      combinators.push(pending);
      compounds.push(parseCompound(piece));
    }
    if (sep) pending = sep.trim() || " ";
  }
  if (!compounds.length) throw new SyntaxError(`empty selector: ${text}`);
  return { compounds, combinators };
}

function parseCompound(text) {
  const compound = { native: "", scope: false, texts: [], has: [], not: [], is: [] };
  let i = 0;
  while (i < text.length) {
    const m = /^:(has-text|has|not|is|where)\(/.exec(text.slice(i));
    if (m) {
      const open = i + m[0].length - 1;
      const end = closing(text, open);
      const arg = text.slice(open + 1, end);
      if (m[1] === "has-text") compound.texts.push(norm(unquote(arg)));
      else if (m[1] === "has" ? !arg.includes(":has-text(") && !arg.includes(":has(") : !needsReader(arg)) compound.native += text.slice(i, end + 1);
      else if (m[1] === "has") compound.has.push(parseList(arg, true));
      else if (m[1] === "not") compound.not.push(parseList(arg));
      else compound.is.push(parseList(arg));
      i = end + 1;
      continue;
    }
    if (text.startsWith(":scope", i) && !/[\w-]/.test(text[i + 6] || "")) {
      compound.scope = true;
      i += 6;
      continue;
    }
    // Plain CSS up to the next pseudo-class this reader may have to read.
    let j = i;
    let quote = "";
    let depth = 0;
    for (; j < text.length; j++) {
      const ch = text[j];
      if (quote) {
        if (ch === "\\") j++;
        else if (ch === quote) quote = "";
      } else if (ch === '"' || ch === "'") quote = ch;
      else if (ch === "(" || ch === "[") depth++;
      else if (ch === ")" || ch === "]") depth--;
      else if (depth === 0 && ch === ":" && /^:(has-text|has|not|is|where)\(|^:scope(?![\w-])/.test(text.slice(j))) break;
    }
    compound.native += text.slice(i, j);
    i = j;
  }
  return compound;
}

function checkCompound(c, doc) {
  if (c.native) doc.createDocumentFragment().querySelector(c.native);
  for (const list of [...c.has, ...c.not, ...c.is]) for (const complex of list) for (const inner of complex.compounds) checkCompound(inner, doc);
}

function matchesCompound(el, c, scope) {
  if (c.scope && el !== scope) return false;
  if (c.native && !el.matches(c.native)) return false;
  if (c.texts.length) {
    const own = norm(el.textContent);
    if (!c.texts.every((t) => own.includes(t))) return false;
  }
  if (!c.has.every((list) => list.some((complex) => hasRelative(el, complex)))) return false;
  if (c.not.some((list) => list.some((complex) => matchesComplex(el, complex, scope)))) return false;
  if (!c.is.every((list) => list.some((complex) => matchesComplex(el, complex, scope)))) return false;
  return true;
}

// Right to left: compound `at` matches `el`, and what is left of it matches
// across its combinator. `anchor` is the element a relative selector (the
// argument of :has) is relative to.
function matchFrom(el, complex, at, scope, anchor) {
  if (!matchesCompound(el, complex.compounds[at], scope)) return false;
  const combinator = complex.combinators[at];
  const next = (node) => (at === 0 ? node === anchor : matchFrom(node, complex, at - 1, scope, anchor));
  if (at === 0 && !anchor) return true;
  if (combinator === ">") return !!el.parentElement && next(el.parentElement);
  if (combinator === "+") return !!el.previousElementSibling && next(el.previousElementSibling);
  if (combinator === "~") {
    for (let n = el.previousElementSibling; n; n = n.previousElementSibling) if (next(n)) return true;
    return false;
  }
  for (let n = el.parentElement; n; n = n.parentElement) if (next(n)) return true;
  return false;
}

const matchesComplex = (el, complex, scope) => matchFrom(el, complex, complex.compounds.length - 1, scope, null);

function hasRelative(el, complex) {
  const last = complex.compounds[complex.compounds.length - 1];
  const pool = complex.combinators[0] === "~" || complex.combinators[0] === "+" ? siblingsAndBelow(el) : [...el.querySelectorAll(last.native || "*")];
  return pool.some((node) => matchFrom(node, complex, complex.compounds.length - 1, el, el));
}

function siblingsAndBelow(el) {
  const out = [];
  for (let n = el.nextElementSibling; n; n = n.nextElementSibling) out.push(n, ...n.querySelectorAll("*"));
  return out;
}

function queryWithText(selector, scope) {
  const found = new Set();
  const scopeEl = scope.nodeType === 1 ? scope : null;
  for (const complex of parseList(selector)) {
    const last = complex.compounds[complex.compounds.length - 1];
    for (const el of scope.querySelectorAll(last.native || "*")) {
      if (matchesComplex(el, complex, scopeEl)) found.add(el);
    }
  }
  // In page order, as the engine returns a list.
  return [...found].sort((a, b) => (a.compareDocumentPosition(b) & 4 ? -1 : 1));
}
