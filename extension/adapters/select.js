// Selectors as form tables write them: CSS, where ` >>> ` steps into the
// shadow root of what the part before it matched. Shared by the table
// reader and the page detector, so a mark matches on the employer's page
// exactly as the reader would match it.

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
        found.push(...within.querySelectorAll(part));
      } catch (_) {
        // A selector the page's engine rejects matches nothing.
      }
    }
    scopes = found;
  }
  return [...new Set(scopes)];
}
