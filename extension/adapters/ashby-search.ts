import type { Operation } from "../runtime/operation";
import { SEARCH_EVENT, SEARCH_PROBE } from "../runtime/ashby-save-events";

// A safety deadline, not an assumption about when a search answers.
const DEADLINE_MS = 30_000;
// How often a wait re-reads the page. Each read is a few DOM queries.
const POLL_MS = 50;
const LOADING = ".ashby-application-form-input-autocomplete-popup-loading";
const EMPTY = ".ashby-application-form-input-autocomplete-popup-empty";

/** Wait until the page shows what `done` checks for, or the deadline passes. */
export async function until(operation: Operation, done: () => boolean): Promise<boolean> {
  const deadline = Date.now() + DEADLINE_MS;
  for (;;) {
    if (done()) return true;
    if (Date.now() >= deadline) return false;
    await operation.sleep(POLL_MS);
  }
}

/**
 * Type `text` into an Ashby autocomplete and return the options it offers
 * for that text, or none when it offers none.
 *
 * A remote search shows "Loading..." through its 300 ms debounce and its
 * request. Between the two, and while a cache-first query has not yet run
 * for the new text, the popup shows the previous text's results with no
 * loading mark. So an option list counts only once it is the list the
 * site's own search returned for this text, as the page-world observer
 * reports it.
 */
export async function searchAshby(
  input: HTMLInputElement,
  text: string,
  operation: Operation,
  type: () => void,
  allOptions: () => HTMLElement[],
): Promise<HTMLElement[]> {
  const returned: string[][] = [];
  const listener = (event: Event) => {
    try {
      const data = JSON.parse((event as CustomEvent).detail);
      if (data.text === text && Array.isArray(data.names)) returned.push(data.names);
    } catch { /* Page messages are untrusted and carry no extension authority. */ }
  };
  document.addEventListener(SEARCH_EVENT, listener);
  try {
    type();
    // React renders the typed text before the next task.
    await operation.sleep(0);
    const popup = () => {
      const id = input.getAttribute("aria-controls");
      return id ? document.getElementById(id) : null;
    };
    const options = (): HTMLElement[] => {
      const list = popup();
      return list ? [...list.querySelectorAll<HTMLElement>('[role="option"]')] : allOptions();
    };
    // Not pending straight after typing: a list filtered in the page, or a
    // search whose debounced text already was this one. Either way the
    // options shown are this text's.
    if (!popup()?.querySelector(LOADING)) return options();
    document.dispatchEvent(new CustomEvent(SEARCH_PROBE, { detail: text }));
    let shown: HTMLElement[] = [];
    const answered = await until(operation, () => {
      const list = popup();
      if (!list || list.querySelector(LOADING)) return false;
      const current = options();
      const texts = current.map((option) => option.innerText.trim());
      // An option may show more than the result's name (a school's
      // country and domain), never less.
      const matches = (names: string[]) => names.length
        ? names.length === texts.length && names.every((name, i) => texts[i]!.startsWith(name.trim()))
        : !!list.querySelector(EMPTY) && !texts.length;
      if (!returned.some(matches)) return false;
      shown = current;
      return true;
    });
    return answered ? shown : [];
  } finally {
    document.removeEventListener(SEARCH_EVENT, listener);
  }
}
