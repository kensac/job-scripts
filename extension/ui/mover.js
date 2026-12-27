// Where the person put the panel, and keeping it out of their way.
//
// The panel opens in the corner placement.js picks. Once the person drags it
// (the grip in its header, or the brand beside it) or moves it from the keyboard
// (arrow keys on the grip, Shift for farther), it stays where they put it:
// across repaints and page steps, across reloads for this site, and for this
// tab when the tab was moved somewhere else. Reset position returns it to the
// automatic corner.
//
// A position is kept as offsets from the panel's nearest corner, so a window
// that resizes keeps it beside the same corner, and it is clamped to the
// viewport on every resize: the panel is never off screen. When a field the
// person focuses (or Find on page focuses) sits under the panel, the panel
// tucks to its edge with a strip left visible, and comes back on hover,
// click or focus.

// The panel's inset from an edge when snapped (panel.css, #jt-apply).
export const INSET = 16;
// The least of the panel always on screen while it is placed.
export const MARGIN = 8;
// How near an edge a drop snaps to it: about a fingertip.
export const SNAP = 32;
// Keyboard steps: a nudge, and with Shift a stride.
export const STEP = 10;
export const STRIDE = 60;
// What a tucked panel leaves on screen: enough to see and to grab.
export const TUCK_STRIP = 28;
// How soon after the person's press or key a focus is theirs.
const GESTURE_MS = 500;

const TAB_KEY = "jt-panel-position";
const siteKey = (host) => `jt-pos:${host}`;

/** A top-left position kept wholly inside the viewport. */
export function clamp(pos, size, view) {
  return {
    x: Math.min(Math.max(pos.x, MARGIN), Math.max(MARGIN, view.w - size.w - MARGIN)),
    y: Math.min(Math.max(pos.y, MARGIN), Math.max(MARGIN, view.h - size.h - MARGIN)),
  };
}

/** The position a drop at `pos` settles to: an edge within SNAP pulls it to INSET. */
export function snap(pos, size, view) {
  let { x, y } = pos;
  if (x < SNAP) x = INSET;
  else if (view.w - (x + size.w) < SNAP) x = view.w - size.w - INSET;
  if (y < SNAP) y = INSET;
  else if (view.h - (y + size.h) < SNAP) y = view.h - size.h - INSET;
  return clamp({ x, y }, size, view);
}

/** A position as offsets from the panel's nearest corner. */
export function toAnchor(pos, size, view) {
  const h = pos.x + size.w / 2 < view.w / 2 ? "left" : "right";
  const v = pos.y + size.h / 2 < view.h / 2 ? "top" : "bottom";
  return {
    h,
    v,
    dx: Math.round(h === "left" ? pos.x : view.w - pos.x - size.w),
    dy: Math.round(v === "top" ? pos.y : view.h - pos.y - size.h),
  };
}

export function fromAnchor(anchor, size, view) {
  return {
    x: anchor.h === "left" ? anchor.dx : view.w - anchor.dx - size.w,
    y: anchor.v === "top" ? anchor.dy : view.h - anchor.dy - size.h,
  };
}

const validAnchor = (a) =>
  !!a && (a.h === "left" || a.h === "right") && (a.v === "top" || a.v === "bottom") && Number.isFinite(a.dx) && Number.isFinite(a.dy);

const overlaps = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/** `signal` ends its listeners on the page when the panel is removed. */
export function createMover({ panel, root, host, signal }) {
  let anchor = null;
  let drag = null;
  const live = document.createElement("div");
  live.className = "jt-sr";
  live.setAttribute("aria-live", "polite");
  const ghost = document.createElement("div");
  ghost.className = "jt-ghost";
  ghost.hidden = true;
  root.append(ghost, live);

  const view = () => ({ w: document.documentElement.clientWidth, h: document.documentElement.clientHeight });
  const size = () => {
    const r = panel.getBoundingClientRect();
    return { w: r.width, h: r.height };
  };
  const announce = (text) => { live.textContent = text; };
  const where = (a) => `${a.v} ${a.h}`;

  function apply(pos) {
    Object.assign(panel.style, { left: `${pos.x}px`, top: `${pos.y}px`, right: "auto", bottom: "auto" });
    panel.dataset.jtPlaced = "true";
  }
  function applyAnchor() {
    if (!anchor || drag) return;
    apply(clamp(fromAnchor(anchor, size(), view()), size(), view()));
  }
  function save() {
    try { sessionStorage.setItem(TAB_KEY, JSON.stringify(anchor)); } catch (_) { /* this page only */ }
    try { chrome.storage.local.set({ [siteKey(location.hostname)]: anchor }); } catch (_) { /* this tab only */ }
  }
  async function load() {
    let saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(TAB_KEY) || "null"); } catch (_) { saved = null; }
    if (!validAnchor(saved)) {
      saved = await new Promise((resolve) => {
        try {
          chrome.storage.local.get(siteKey(location.hostname), (got) => resolve(got?.[siteKey(location.hostname)] || null));
        } catch (_) {
          resolve(null);
        }
      });
    }
    if (validAnchor(saved) && !anchor) {
      anchor = saved;
      applyAnchor();
    }
  }
  function reset() {
    anchor = null;
    try { sessionStorage.removeItem(TAB_KEY); } catch (_) { /* nothing kept */ }
    try { chrome.storage.local.remove(siteKey(location.hostname)); } catch (_) { /* nothing kept */ }
    Object.assign(panel.style, { left: "", top: "", right: "", bottom: "" });
    delete panel.dataset.jtPlaced;
    announce("Panel returned to its automatic place.");
  }
  function settle(pos, verb) {
    const s = size();
    const v = view();
    const final = snap(pos, s, v);
    apply(final);
    anchor = toAnchor(final, s, v);
    save();
    announce(`Panel ${verb} to the ${where(anchor)}.`);
  }

  // Pointer drag from the grip or the brand. The panel follows the pointer
  // directly (no transition), and the outline shows where a drop will snap.
  const handleOf = (target) => target.closest?.("[data-jt-drag]");
  panel.addEventListener("pointerdown", (ev) => {
    const handle = handleOf(ev.target);
    if (!handle || ev.button !== 0 || ev.target.closest("button:not([data-jt-drag])")) return;
    ev.preventDefault();
    untuck();
    const r = panel.getBoundingClientRect();
    drag = { id: ev.pointerId, px: ev.clientX, py: ev.clientY, x: r.left, y: r.top, handle };
    handle.setPointerCapture?.(ev.pointerId);
    panel.classList.add("dragging");
  });
  panel.addEventListener("pointermove", (ev) => {
    if (!drag || ev.pointerId !== drag.id) return;
    const s = size();
    const v = view();
    const pos = clamp({ x: drag.x + ev.clientX - drag.px, y: drag.y + ev.clientY - drag.py }, s, v);
    apply(pos);
    drag.pos = pos;
    const target = snap(pos, s, v);
    const snapping = target.x !== pos.x || target.y !== pos.y;
    ghost.hidden = !snapping;
    if (snapping) Object.assign(ghost.style, { left: `${target.x}px`, top: `${target.y}px`, width: `${s.w}px`, height: `${s.h}px` });
  });
  const endDrag = (ev) => {
    if (!drag || ev.pointerId !== drag.id) return;
    const moved = drag.pos;
    drag.handle.releasePointerCapture?.(ev.pointerId);
    drag = null;
    ghost.hidden = true;
    panel.classList.remove("dragging");
    if (moved) settle(moved, "moved");
  };
  panel.addEventListener("pointerup", endDrag);
  panel.addEventListener("pointercancel", endDrag);

  // Arrow keys on the grip move the panel; Shift moves it farther.
  panel.addEventListener("keydown", (ev) => {
    if (!handleOf(ev.target) || !ev.key.startsWith("Arrow")) return;
    ev.preventDefault();
    const by = ev.shiftKey ? STRIDE : STEP;
    const r = panel.getBoundingClientRect();
    const dx = ev.key === "ArrowLeft" ? -by : ev.key === "ArrowRight" ? by : 0;
    const dy = ev.key === "ArrowUp" ? -by : ev.key === "ArrowDown" ? by : 0;
    const pos = clamp({ x: r.left + dx, y: r.top + dy }, size(), view());
    apply(pos);
    anchor = toAnchor(pos, size(), view());
    save();
    announce(`Panel moved to the ${where(anchor)}.`);
  });

  // Out of the way of what the person is working on.
  function tuck() {
    if (panel.classList.contains("tucked") || drag) return;
    const r = panel.getBoundingClientRect();
    const side = r.left + r.width / 2 < view().w / 2 ? "left" : "right";
    panel.dataset.jtTuck = side;
    panel.style.setProperty("--jt-tuck", `${side === "left" ? -(r.left + r.width - TUCK_STRIP) : view().w - r.left - TUCK_STRIP}px`);
    panel.classList.add("tucked");
    announce("Panel tucked aside so the field is visible. Hover or focus it to bring it back.");
  }
  function untuck() {
    if (!panel.classList.contains("tucked")) return;
    panel.classList.remove("tucked");
    delete panel.dataset.jtTuck;
  }
  // Focus the person moved: a press or a key just before it. The fill
  // focuses each control it types into, and tucking for those slid the
  // panel out and back field after field while the person only watched.
  let gesture = -Infinity;
  const person = (ev) => {
    if (ev.isTrusted && !host.contains(ev.target)) gesture = ev.timeStamp;
  };
  document.addEventListener("pointerdown", person, { capture: true, signal });
  document.addEventListener("keydown", person, { capture: true, signal });
  function avoid(ev) {
    if (ev && !(ev.timeStamp - gesture <= GESTURE_MS)) return;
    const el = document.activeElement;
    if (!el || el === document.body || el === host || host.contains(el) || el.tagName === "IFRAME") return untuck();
    const field = el.getBoundingClientRect();
    if (field.width === 0 && field.height === 0) return;
    // Judged against where the panel sits, not the strip a tucked one shows:
    // its offset as drawn now, partway through its slide included. The slide's
    // end, read while it ran, put the panel's home off the field and sent it
    // back over the field the person had tabbed into.
    const transform = getComputedStyle(panel).transform;
    const shift = transform && transform !== "none" ? new DOMMatrixReadOnly(transform).m41 : 0;
    const r = panel.getBoundingClientRect();
    const home = { left: r.left - shift, right: r.right - shift, top: r.top, bottom: r.bottom };
    if (overlaps(home, field)) tuck();
    else untuck();
  }
  document.addEventListener("focusin", avoid, { capture: true, signal });
  panel.addEventListener("pointerenter", untuck);
  panel.addEventListener("focusin", untuck);
  addEventListener("resize", applyAnchor, { passive: true, signal });

  return { load, reset, applyAnchor, avoid, get placed() { return !!anchor; } };
}
