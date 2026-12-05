// Finding the reader for a form on a host the manifest cannot name.
//
// An ATS often serves its careers site from the employer's own domain
// (Avature on jobs.siemens.com, Eightfold on jobs.northropgrumman.com,
// JazzHR on careers.<employer>.com). No match pattern can list those hosts,
// so this script runs on every page the manifest gives no reader and looks
// for the marks the ATS's own page carries: the recipe's `embeddedPaths`,
// the same marks recipe.js uses to choose its table on a host of its own.
// When one is found it asks the background worker to put that recipe's
// content script in this frame, which then runs exactly as it would on the
// ATS's own host. Nothing else happens here: no network, no storage, no
// message unless a page carries a mark.

// A form table's marks are CSS selectors (`css`); a converted recipe's are
// XPath (`marks`).
import { selectAll } from "../adapters/select.js";

export type Detector = { name: string; marks?: string[][]; css?: string[][] };

/** True when every path of any one group finds a node. */
export function pageCarries(marks: string[][], doc: Document): boolean {
  return marks.some(group => group.length > 0 && group.every(path => {
    try {
      return doc.evaluate(path, doc, null, 7 /* ORDERED_NODE_SNAPSHOT_TYPE */, null).snapshotLength > 0;
    } catch (_) {
      // A path this page's XPath engine rejects finds nothing.
      return false;
    }
  }));
}

/** True when every selector of any one group matches, as the table reader matches it. */
export function pageMatches(groups: string[][], doc: Document): boolean {
  return groups.some(group => group.length > 0 && group.every(selector => selectAll(selector, doc).length > 0));
}

export function detectReader(detectors: Detector[], doc: Document): string | null {
  return detectors.find(d => (d.marks ? pageCarries(d.marks, doc) : false) || (d.css ? pageMatches(d.css, doc) : false))?.name ?? null;
}

// The marks are page-level (a meta tag, the ATS's script, its form id), so
// they are there when the page settles; a single-page app may add them a
// little later. Look once at idle, then on DOM changes at most once per
// RECHECK_MS until WATCH_MS has passed.
const RECHECK_MS = 1000;
const WATCH_MS = 15000;
const OWNER = Symbol.for("job-tracker.application-owner");

export function watchForReader(
  detectors: Detector[],
  request: (name: string) => void,
  { doc = document, win = window, recheckMs = RECHECK_MS, watchMs = WATCH_MS } = {},
): () => void {
  let done = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const observer = new win.MutationObserver(() => schedule());
  const stop = () => {
    done = true;
    observer.disconnect();
    if (timer) clearTimeout(timer);
  };
  const check = () => {
    timer = undefined;
    if (done) return;
    // A reader the manifest started, or one injected earlier, owns the frame.
    const owner = Reflect.get(win, OWNER) as { hasAdapter?: boolean } | undefined;
    if (owner?.hasAdapter) return stop();
    const name = detectReader(detectors, doc);
    if (name) {
      stop();
      request(name);
    }
  };
  const schedule = () => {
    if (!done && !timer) timer = setTimeout(check, recheckMs);
  };
  if (!detectors.length) return stop;
  check();
  if (!done) {
    observer.observe(doc.documentElement, { childList: true, subtree: true });
    setTimeout(stop, watchMs);
  }
  return stop;
}
