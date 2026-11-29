export function createRecipeSelectors(operation) {
  const sleep = (ms) => operation.sleep(ms);
  const clean = (s) => (s || "").replace(/\s+/g, " ").replace(/[*✱]\s*$/, "").trim();
  const list = (x) => (Array.isArray(x) ? x : x ? [x] : []);
  const matchesPattern = (pattern, url) => {
    const re = new RegExp(
      "^" + pattern.split("*").map((s) => s.replace(/[.+?^${}()|[\]\\]/g, "\\$&")).join(".*") + "$",
    );
    return re.test(url);
  };

  // XPath with the table's placeholders: %INPUTPATH% is the field's own
  // path, %VALUE% and its cases the value being filled, %NUMBER0% and
  // %INDEX0% the entry of a repeated group, one- and zero-based.
  function expand(path, ctx) {
    const v = String(ctx.value ?? "");
    const raw = String(ctx.raw ?? v);
    return path
      .replaceAll("%INPUTPATH%", ctx.inputPath || "")
      .replaceAll("%UPPERUNMAPPEDVALUE%", raw.toUpperCase())
      .replaceAll("%LOWERUNMAPPEDVALUE%", raw.toLowerCase())
      .replaceAll("%UNMAPPEDVALUE%", raw)
      .replaceAll("%UPPERVALUE%", v.toUpperCase())
      .replaceAll("%LOWERVALUE%", v.toLowerCase())
      .replaceAll("%VALUE%", v)
      .replaceAll("%NUMBER0%", String((ctx.index ?? 0) + 1))
      .replaceAll("%INDEX0%", String(ctx.index ?? 0))
      .replaceAll("%LENGTHPLUSONE0%", String((ctx.length ?? 0) + 1));
  }
  function evaluate(path, root) {
    const out = [];
    try {
      const it = document.evaluate(path, root, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
      for (let i = 0; i < it.snapshotLength; i++) out.push(it.snapshotItem(i));
    } catch (_) {
      // A selector the page's XPath engine rejects is a selector that
      // matches nothing.
    }
    return out;
  }
  // XPath stops at a shadow root, and web-component forms (SmartRecruiters'
  // spl-input, ADP's sdf-input, SuccessFactors' ui5 widgets) keep their
  // controls inside one. The tables write the boundary as a step:
  // `.//spl-input/shadow-root//input`. Each part after a boundary is
  // evaluated inside the shadow root of every node the part before it
  // found. A shadow root is not a context node XPath accepts, so the part
  // runs from each of the root's top-level elements instead: `//x` (any
  // depth below the root) as `descendant-or-self::x`, and `/x` or
  // `/self::x` (a top-level element) as `self::x`.
  function $x(path, root = document) {
    const [head, ...parts] = path.split(/\/shadow-root(?=\/)/);
    let nodes = evaluate(head, root);
    for (const part of parts) {
      const step = part.startsWith("//") ? `descendant-or-self::${part.slice(2)}` : part.startsWith("/self::") ? part.slice(1) : `self::${part.slice(1)}`;
      nodes = nodes.flatMap((node) => {
        const shadow = shadowRootOf(node);
        return shadow ? [...shadow.children].flatMap((top) => evaluate(step, top)) : [];
      });
    }
    return nodes;
  }
  // An open root is on the element; a closed one only an extension can reach.
  const shadowRootOf = (node) => {
    if (node.nodeType !== Node.ELEMENT_NODE) return null;
    try {
      return node.shadowRoot || globalThis.chrome?.dom?.openOrClosedShadowRoot?.(node) || null;
    } catch (_) {
      return null;
    }
  };
  const text = (node) => (node && node.nodeType === Node.TEXT_NODE ? node.textContent : node ? node.innerText || node.textContent : "");
  const visible = (el) => !!el && (el.nodeType !== Node.ELEMENT_NODE || el.offsetParent !== null || el.getClientRects().length > 0 || el.type === "file" || el.type === "hidden");
  // A variant marked hidden may fill an element the page does not show (a
  // radio behind a styled label); everything else must be visible.
  function first(paths, ctx = {}, root = document, allowHidden = false) {
    for (const p of list(paths)) {
      const hit = $x(expand(p, ctx), root).find((el) => allowHidden || visible(el));
      if (hit) return { el: hit, path: expand(p, ctx) };
    }
    return null;
  }
  async function waitFirst(paths, ctx, root, allowHidden, ms) {
    await operation.checkpoint();
    const deadline = Date.now() + (ms || 0);
    for (;;) {
      const hit = first(paths, ctx, root, allowHidden);
      if (hit || Date.now() >= deadline) return hit;
      await sleep(150);
    }
  }
  // Nested lists of paths: every path in an inner list must match for the
  // inner list to count, any inner list matching is a match.
  const anyGroup = (groups) => list(groups).some((g) => list(g).length && list(g).every((p) => $x(p).length));

  return { clean, list, matchesPattern, expand, $x, text, visible, first, waitFirst, anyGroup };
}
