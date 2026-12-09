// Where one Autofill click's time went: each phase's end, in milliseconds
// from the click. Every page capture carries it (report-capture.js), so a
// slow fill is read from its automatic report rather than reproduced, and
// each mark is also a User Timing mark ("jt:<phase>") that DevTools'
// Performance panel and a page's own performance.getEntriesByType("mark")
// show beside the site's requests.
export function createFillTiming(now = () => performance.now()) {
  let origin = 0;
  let phases = [];
  return {
    start() {
      origin = now();
      phases = [];
      this.mark("click");
    },
    mark(phase) {
      phases.push([phase, Math.round(now() - origin)]);
      try { performance.mark(`jt:${phase}`); } catch (_) { /* Timing is diagnostic only. */ }
    },
    get phases() {
      return Object.fromEntries(phases);
    },
  };
}
