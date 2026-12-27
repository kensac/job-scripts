// The panel's DOM, and nothing about applying.
//
// It runs in whichever frame SHOWS the panel: the top frame when the form is
// embedded in an iframe (README, "Where the panel sits"). It paints HTML and
// reports which control the person used; every decision about WHAT to paint
// stays in runtime/application.js, beside the form.
import { mountAnswerReview } from "./answer-review";
import { placePanel } from "./placement.js";
import { toWorker } from "../runtime/worker";
import { createMover } from "./mover.js";

export function panelSurface() {
  const key = Symbol.for("job-tracker.panel");
  if (window[key]) return window[key];

  // Every event carries the panel's current input values, so the frame that
  // owns the flow never has to ask for one across a frame boundary.
  const values = (root) => {
    const out = {};
    for (const el of root.querySelectorAll("input, textarea, select")) {
      if (el.id) out[el.id] = el.type === "checkbox" || el.type === "radio" ? el.checked : el.value;
    }
    return out;
  };

  function build(onEvent) {
    let host = null;
    let panel = null;
    let review = null;
    let mounted = null;

    // The host is a manual popover, so the browser puts it in the TOP LAYER.
    // position: fixed alone is not enough: a transform, filter,
    // backdrop-filter, contain or perspective on any ancestor makes that
    // ancestor the containing block, and the panel then scrolls with the page
    // as though it were pinned to the form. The top layer has no ancestor to
    // take the job, and it paints above every stacking context, so a page
    // cannot cover the panel either. "manual" means nothing dismisses it: not
    // Escape, not a click elsewhere. Where showPopover is missing the append
    // still stands and the panel behaves as it did before.
    const attach = () => {
      document.body.appendChild(host);
      try {
        host.showPopover();
      } catch (_) {
        // Already open, or a browser without the top layer. Either is fine.
      }
    };

    const mount = () => {
      mounted = new AbortController();
      const { signal } = mounted;
      host = document.createElement("div");
      host.id = "jt-apply-host";
      host.setAttribute("popover", "manual");
      const root = host.attachShadow({ mode: "open" });
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = chrome.runtime.getURL("panel.css");
      panel = document.createElement("div");
      panel.id = "jt-apply";
      root.append(link, panel);
      // One delegated listener per kind, so a repaint never loses a handler
      // and the frame that owns the flow binds by id rather than by node.
      // Escape minimises, from anywhere in the panel but a text box, where
      // it belongs to the box. Expanding again is the + button.
      panel.addEventListener("keydown", (ev) => {
        if (ev.key !== "Escape" || panel.classList.contains("collapsed")) return;
        if (ev.target.closest("input, textarea, select")) return;
        onEvent({ type: "click", id: "jt-min", values: values(panel) });
      });
      for (const type of ["click", "change"]) {
        panel.addEventListener(type, (ev) => {
          const el = ev.target.closest("[id]");
          if (!el) return;
          // Where the panel sits is this frame's own business.
          if (el.id === "jt-drag") return;
          if (el.id === "jt-reset-pos") {
            if (type === "click") { mover.reset(); place({ anew: true }); }
            return;
          }
          onEvent({ type, id: el.id, values: values(panel) });
        });
      }
      attach();
      mover = createMover({ panel, root, host, signal });
      void mover.load();
      // The corner is checked when the panel paints or changes size, and
      // chosen afresh when the window does. Never on a scroll: the page's
      // buttons pass under a corner as it scrolls, and choosing again then
      // sent the panel across the window and back over and over (a long
      // form with a Continue down each side). One measure per frame at most.
      let queued = false;
      let fresh = false;
      const measure = () => {
        queued = false;
        const again = fresh;
        fresh = false;
        // A panel the person placed stays placed, clamped to the window;
        // until then, the corner that covers fewer of the page's actions.
        if (mover.placed) mover.applyAnchor();
        else placePanel(panel, host, { fresh: again });
      };
      place = ({ anew = false } = {}) => {
        fresh ||= anew;
        if (queued) return;
        queued = true;
        requestAnimationFrame(measure);
      };
      addEventListener("resize", () => place({ anew: true }), { passive: true, signal });
      const observer = new ResizeObserver(() => place());
      observer.observe(panel);
      signal.addEventListener("abort", () => observer.disconnect());
    };
    let place = (_options = {}) => {};
    let mover = null;

    // By id without a selector: a field's key is its own, and keys carry
    // colons and other characters a selector would have to escape.
    const byId = (id) => {
      for (const el of panel ? panel.querySelectorAll("[id]") : []) if (el.id === id) return el;
      return null;
    };

    return {
      // A hydrating app (Greenhouse's board is a Remix app) throws the host
      // out with the markup it did not render. The host is what the page can
      // remove, so it is what "still there" asks about: panel.isConnected
      // would be true for a panel inside a shadow root whose host is gone.
      ensure() {
        if (host && !host.isConnected) attach();
      },
      paint(html, { theme, collapsed } = {}) {
        review?.unmount();
        review = null;
        if (!host) mount();
        else if (!host.isConnected) attach();
        if (theme) panel.setAttribute("data-jt-theme", theme);
        else panel.removeAttribute("data-jt-theme");
        panel.classList.toggle("collapsed", !!collapsed);
        panel.innerHTML = html;
        place();
      },
      review(model) {
        const node = byId("jt-answer-review");
        if (!node) return;
        if (!review) review = mountAnswerReview(node, onEvent);
        review.render(model);
      },
      appearance({ theme, collapsed }) {
        if (!panel) return;
        if (theme) panel.setAttribute("data-jt-theme", theme);
        else panel.removeAttribute("data-jt-theme");
        panel.classList.toggle("collapsed", !!collapsed);
      },
      // One region repainted in place, for the report box, which opens and
      // closes without disturbing the result above it.
      region(id, html) {
        const el = byId(id);
        if (el) el.innerHTML = html;
      },
      // A control's transient state: a button disabled while its request is
      // in flight, and the word it shows while it waits.
      mark(id, props) {
        const el = byId(id);
        if (!el) return;
        if ("disabled" in props) el.disabled = props.disabled;
        if ("text" in props) el.textContent = props.text;
        if ("label" in props) { el.setAttribute("aria-label", props.label); el.setAttribute("title", props.label); }
        if ("expanded" in props) el.setAttribute("aria-expanded", String(props.expanded));
      },
      // What the panel says, so a page's own text can be read without it.
      text: () => (panel ? panel.innerText : ""),
      remove() {
        review?.unmount();
        review = null;
        mounted?.abort();
        if (host) host.remove();
        host = null;
        panel = null;
      },
    };
  }

  // ONE PANEL PER DOCUMENT. A page can match a content script in its top
  // frame and in a nested frame as well (an ATS embedded in an ATS), and two
  // of these stacked in the same corner is worse than one panel that the
  // later flow paints over. Events go to whoever asked most recently, which
  // is the flow that painted what the person is looking at.
  let instance = null;
  let notify = () => {};
  function create(onEvent) {
    notify = onEvent;
    if (!instance) instance = build((event) => notify(event));
    return instance;
  }

  window[key] = { create };

  // Driven from another frame: application.js cannot reach this document, so the
  // background worker relays an operation in and an event back out. The
  // listener is installed on every frame this file lands in and does nothing
  // until an operation arrives, so the frame that mounts its own panel simply
  // never sends one.
  let served = null;
  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (!msg || msg.kind !== "panel-op") return;
    if (!served) {
      served = create((event) => {
        // Nothing waits on the answer: the worker's reply exists only so the
        // message port closes cleanly.
        void toWorker({ kind: "panel-event", event });
      });
    }
    if (!["paint", "region", "mark", "ensure", "remove", "review", "appearance"].includes(msg.op) || !Array.isArray(msg.args)) {
      reply({ ok: false });
      return;
    }
    served[msg.op](...msg.args);
    if (msg.op === "remove") served = null;
    reply({ ok: true });
  });

  return window[key];
}
