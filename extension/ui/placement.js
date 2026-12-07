// Which top corner the panel takes: the one that covers fewer of the page's
// own main actions. A posting page often puts its Apply button top right,
// where the panel opens (BambooHR's and amazon.jobs's job cards), and a panel
// over that button hides the one thing the person came to press.

// What a page's main action says. Short labels only: a long link that merely
// mentions applying is prose, not the button.
const ACTION = /\b(apply|submit|continue|next|sign in|log in|create account)\b/i;
const LABEL_MAX = 40;
// The panel's own inset from the viewport edge (panel.css, #jt-apply).
const INSET = 16;

const visibleRect = (el) => {
  const rect = el.getBoundingClientRect();
  return rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < innerHeight ? rect : null;
};

/** The page's main actions on screen, outside the panel's own host. */
export function pageActions(doc, host) {
  const out = [];
  for (const el of doc.querySelectorAll("button, a[href], [role=button], input[type=submit], input[type=button]")) {
    if (host && host.contains(el)) continue;
    const label = (el.tagName === "INPUT" ? el.value : el.textContent || el.getAttribute("aria-label") || "").trim();
    if (!label || label.length > LABEL_MAX || !ACTION.test(label)) continue;
    const rect = visibleRect(el);
    if (rect) out.push(rect);
  }
  return out;
}

const overlaps = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/**
 * The corner to take. With no corner yet, "right" unless the left covers
 * fewer actions. Holding one, it stays unless the other covers fewer: a
 * corner is left for a reason, never for a tie, so the panel does not cross
 * the window and back as the page under it changes.
 * @param {{ width: number, height: number, viewport: number, actions: { left: number, right: number, top: number, bottom: number }[], current?: string }} at
 */
export function chooseSide({ width, height, viewport, actions, current }) {
  const box = (left) => ({ left, right: left + width, top: INSET, bottom: INSET + height });
  const corners = { left: box(INSET), right: box(viewport - INSET - width) };
  const covered = (side) => actions.filter((a) => overlaps(corners[side], a)).length;
  const held = current === "left" ? "left" : "right";
  const other = held === "left" ? "right" : "left";
  return covered(other) < covered(held) ? other : held;
}

/**
 * Puts the panel in the corner that covers fewer of the page's actions.
 * `fresh` chooses again from nothing (the window changed shape); otherwise
 * the corner it holds is kept unless the other is clearer.
 */
export function placePanel(panel, host, { fresh = false } = {}) {
  if (!panel?.isConnected) return;
  const { width, height } = panel.getBoundingClientRect();
  const current = fresh ? undefined : panel.dataset.jtSide;
  const side = chooseSide({ width, height, viewport: document.documentElement.clientWidth, actions: pageActions(document, host), current });
  if (panel.dataset.jtSide !== side) panel.dataset.jtSide = side;
}
