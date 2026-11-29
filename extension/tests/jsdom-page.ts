import { JSDOM } from "jsdom";
import { Operation } from "../runtime/operation";
import type { AdapterContext } from "../adapters/types";

// A page from saved markup, with XPath. The recipes find everything by
// XPath, which happy-dom does not implement, so a recipe is read against
// a real page's markup here. The page's globals are installed the way a
// content script sees them.
const GLOBALS = ["window", "document", "location", "navigator", "Node", "Element", "HTMLElement", "HTMLInputElement", "HTMLTextAreaElement", "HTMLSelectElement", "Event", "MouseEvent", "KeyboardEvent", "InputEvent", "FocusEvent", "CustomEvent", "XPathResult", "MutationObserver", "getComputedStyle"] as const;

export function jsdomPage(url: string, html: string) {
  const dom = new JSDOM(html, { url, pretendToBeVisual: true });
  const window = dom.window;
  for (const key of GLOBALS) {
    const value = key === "window" ? window : key === "getComputedStyle" ? window.getComputedStyle.bind(window) : Reflect.get(window, key);
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
  }
  // jsdom lays nothing out, so every element would read as hidden to the
  // recipes' visibility check. Give each element one box.
  Object.defineProperty(window.HTMLElement.prototype, "offsetParent", { configurable: true, get() { return this.parentElement; } });
  const operation = new Operation(() => window.location.href, () => {});
  const context: AdapterContext = { operation, profile: {}, getPublicJson: async () => ({ ok: false }) };
  return { window, document: window.document, operation, context, close: () => window.close() };
}
