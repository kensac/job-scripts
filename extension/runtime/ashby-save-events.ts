export const SAVE_EVENT = "job-tracker:ashby-save";
export const SAVE_PROBE = "job-tracker:ashby-save-probe";
export const SEARCH_EVENT = "job-tracker:ashby-search";
export const SEARCH_PROBE = "job-tracker:ashby-search-probe";

// The mutations that save one form path, and the field their response names
// the saved form under: a typed or chosen answer, and an uploaded file once
// its upload has finished. Checked against Ashby's frontend bundle on
// 2026-12-08.
const SAVES: Record<string, string> = {
  ApiSetFormValue: "setFormValue",
  ApiSetFormValueToFile: "setFormValueToFile",
};

// The searches behind Ashby's autocomplete inputs, by operation: the
// variable holding the typed text and where the response lists its results.
// Checked against Ashby's frontend bundle on 2026-11-29.
const SEARCHES: Record<string, { text: string; names: (data: any) => unknown }> = {
  ApiAutocompleteGeoLocation: { text: "text", names: data => data?.result?.suggestions?.map((s: any) => s?.name) },
  ApiSearchSchoolByCanonicalName: { text: "name", names: data => data?.result?.map((s: any) => s?.name) },
};

/** Observe the site's own requests. Never initiate, retry, or change one. */
export function observeAshbySaves(): void {
  const emit = (type: string, detail: object) => document.dispatchEvent(new CustomEvent(type, { detail: JSON.stringify(detail) }));
  document.addEventListener(SAVE_PROBE, () => emit(SAVE_EVENT, { phase: "ready" }));
  // Every result list each searched text has produced on this page. Ashby's
  // query is cache-first, so retyping a text shows its results without a
  // request; a probe replays what that text returned.
  const searched = new Map<string, string[][]>();
  document.addEventListener(SEARCH_PROBE, event => {
    const text = (event as CustomEvent).detail;
    if (typeof text !== "string") return;
    for (const names of searched.get(text) || []) emit(SEARCH_EVENT, { text, names });
  });
  const original = window.fetch;
  let sequence = 0;
  window.fetch = function (input, init) {
    let tracked: { id: number; path: string; saved: string } | undefined;
    let search: { text: string; names: (data: any) => unknown } | undefined;
    try {
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, location.href);
      if (url.origin === location.origin && url.pathname === "/api/non-user-graphql" && typeof init?.body === "string") {
        const body = JSON.parse(init.body);
        const saved = SAVES[body.operationName];
        if (saved && typeof body.variables?.path === "string") {
          tracked = { id: ++sequence, path: body.variables.path, saved };
          emit(SAVE_EVENT, { id: tracked.id, path: tracked.path, phase: "started" });
        }
        const shape = SEARCHES[body.operationName];
        const text = shape && body.variables?.[shape.text];
        if (shape && typeof text === "string") search = { text, names: shape.names };
      }
    } catch { /* An unrelated request must retain its original behavior. */ }
    const pending = original.call(this, input, init);
    if (tracked) {
      const { saved, ...receipt } = tracked;
      void pending.then(async response => {
        try {
          const body = await response.clone().json();
          const accepted = response.ok && !body.errors?.length && body.data?.[saved] != null;
          emit(SAVE_EVENT, { ...receipt, phase: accepted ? "accepted" : "failed" });
        } catch { emit(SAVE_EVENT, { ...receipt, phase: "failed" }); }
      }, () => emit(SAVE_EVENT, { ...receipt, phase: "failed" }));
    }
    if (search) {
      const { text, names: read } = search;
      // A failed search leaves the popup with no results, and is not cached.
      const failed = () => emit(SEARCH_EVENT, { text, names: [] });
      void pending.then(async response => {
        try {
          const names = read((await response.clone().json()).data);
          if (!response.ok || !Array.isArray(names) || !names.every(name => typeof name === "string")) return failed();
          searched.set(text, [...(searched.get(text) || []), names]);
          emit(SEARCH_EVENT, { text, names });
        } catch { failed(); }
      }, failed);
    }
    return pending;
  };
}
