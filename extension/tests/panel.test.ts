import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";

import { panelSurface } from "../ui/panel.js";

test("a removed panel no longer follows the window", () => {
  const { window } = new JSDOM("", { url: "https://x.test/apply" });
  let observed = 0;
  const globals = {
    window,
    document: window.document,
    location: window.location,
    sessionStorage: window.sessionStorage,
    // jsdom takes only its own signals.
    AbortController: Reflect.get(window, "AbortController"),
    addEventListener: window.addEventListener.bind(window),
    requestAnimationFrame: (run: () => void) => run(),
    ResizeObserver: class { observe() { observed += 1; } disconnect() { observed -= 1; } },
    chrome: { runtime: { getURL: (path: string) => path, onMessage: { addListener() {} } } },
  };
  for (const [key, value] of Object.entries(globals)) Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
  // Where the person put the panel, which a resize applies again.
  window.sessionStorage.setItem("jt-panel-position", JSON.stringify({ h: "left", v: "top", dx: 30, dy: 40 }));

  const surface = panelSurface().create(() => {});
  surface.paint("<p>form</p>");
  const panel = window.document.getElementById("jt-apply-host")!.shadowRoot!.getElementById("jt-apply")!;
  const movedByResize = () => {
    panel.style.left = "";
    window.dispatchEvent(new window.Event("resize"));
    return panel.style.left !== "";
  };
  assert.equal(movedByResize(), true);
  assert.equal(observed, 1);
  surface.remove();
  assert.equal(movedByResize(), false);
  assert.equal(observed, 0);
  window.close();
});
