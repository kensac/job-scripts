import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { createRoot } from "react-dom/client";
import { createAdapter } from "../../adapters/ashby";
import { Operation } from "../../runtime/operation";
import { releaseAutomationFocus } from "../../runtime/focus";
import { observeAshbySaves } from "../../runtime/ashby-save-events";

// Ashby's location question as its frontend bundle builds it, read on
// 2026-11-29 (jobs.ashbyhq.com, components JH and yWe). The input keeps its
// own text, shows the saved place's name, and reverts to it on blur.
// Emptying the text saves null. Typing opens the popup and searches after a
// 300 ms debounce, and the popup shows "Loading..." while the debounce or
// the query is pending. The query is cache-first, and until it runs for the
// new text the popup shows the previous text's results. Choosing a result
// saves {text, providerLocationId} through ApiSetFormValue. No employer
// requests are made by this fixture.
const params = new URLSearchParams(location.search);
const latency = Number(params.get("geo-latency") || 150);
const GEO: Record<string, string[]> = {
  "Jersey City, NJ, United States": ["Jersey City, New Jersey, United States", "New Jersey, United States", "Jersey", "Jersey, Arkansas, United States"],
  "Jersey City": ["Jersey City, New Jersey, United States", "City of Industry, California, United States"],
  NJ: ["New Jersey, United States", "Njombe, Njombe, Tanzania"],
};
const providerId = (name: string) => name.toLowerCase().replace(/[^a-z]+/g, "_");

const saves: unknown[] = [];
window.fetch = async (_input, init) => {
  const request = JSON.parse(String(init?.body));
  await new Promise(resolve => setTimeout(resolve, request.operationName === "ApiAutocompleteGeoLocation" ? latency : 200));
  if (request.operationName === "ApiAutocompleteGeoLocation") {
    const found = GEO[request.variables.text] || [];
    // The geocoder's own order, which says nothing of where the person lives.
    const names = params.has("reverse") ? [...found].reverse() : found;
    document.body.dataset.searches = String(Number(document.body.dataset.searches || 0) + 1);
    return Response.json({ data: { result: { suggestions: names.map(name => ({ name, geoLocationPath: [{ name, type: "City", providerLocationId: providerId(name) }] })) } } });
  }
  saves.push(request.variables.value);
  document.body.dataset.saves = JSON.stringify(saves);
  return Response.json({ data: { setFormValue: { id: "fixture", path: request.variables.path } } });
};
observeAshbySaves();

type Suggestion = { name: string; geoLocationPath: { providerLocationId: string }[] };
type Saved = { text: string; providerLocationId: string } | null;

function useDebounce<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

const cache = new Map<string, Suggestion[]>();
function useLazyGeoQuery(): [(text: string) => void, { loading: boolean; data: Suggestion[] | undefined }] {
  const [state, setState] = useState<{ loading: boolean; data: Suggestion[] | undefined }>({ loading: false, data: undefined });
  const latest = useRef("");
  const execute = useRef((text: string) => {
    latest.current = text;
    const cached = cache.get(text);
    if (cached) { setState({ loading: false, data: cached }); return; }
    setState(previous => ({ loading: true, data: previous.data }));
    void fetch("/api/non-user-graphql?op=ApiAutocompleteGeoLocation", {
      method: "POST", body: JSON.stringify({ operationName: "ApiAutocompleteGeoLocation", variables: { text, locationTypes: ["Country", "Region", "City"] } }),
    }).then(response => response.json()).then(body => {
      cache.set(text, body.data.result.suggestions);
      if (latest.current === text) setState({ loading: false, data: body.data.result.suggestions });
    });
  }).current;
  return [execute, state];
}

function Autocomplete({ onSelect, selectedItemText, onSearch, results, searchLoading }: {
  onSelect: (result: Suggestion | null) => void; selectedItemText: string | undefined; onSearch: (text: string) => void;
  results: Suggestion[] | undefined; searchLoading: boolean;
}) {
  const [text, setText] = useState(selectedItemText ?? "");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { setText(selectedItemText ?? ""); }, [selectedItemText]);
  const select = (result: Suggestion) => { onSelect(result); setActive(null); setOpen(false); onSearch(""); input.current?.focus(); };
  const empty = results == null || results.length === 0;
  return <>
    <div className="_inputContainer_d7ago_28">
      <input ref={input} className="_input_d7ago_28 ashby-application-form-input-autocomplete" placeholder="Start typing..."
        aria-autocomplete="list" aria-expanded={open} aria-haspopup="listbox" role="combobox" aria-controls={open ? "location-listbox" : undefined}
        value={text}
        onChange={event => {
          const next = event.target.value;
          setText(next);
          if (!next.trim()) onSelect(null); else { setOpen(true); setActive(0); }
          onSearch(next);
        }}
        onBlur={() => setText(selectedItemText ?? "")}
        onKeyDown={event => { if (event.key === "Enter" && active != null && results?.[active]) select(results[active]); }} />
    </div>
    {open && createPortal(<div data-floating-ui-portal=""><div id="location-listbox" role="listbox">
      <div className="ashby-application-form-input-autocomplete-popup">
        {searchLoading
          ? <div className="ashby-application-form-input-autocomplete-popup-loading">Loading...</div>
          : empty
            ? <div className="ashby-application-form-input-autocomplete-popup-empty"><p>No results</p></div>
            : results!.map((result, index) => <div key={index} role="option" aria-selected={active === index}
              className="ashby-application-form-input-autocomplete-popup-result" onClick={() => select(result)}>{result.name}</div>)}
      </div>
    </div></div>, document.body)}
  </>;
}

function LocationField() {
  const [saved, setSaved] = useState<Saved>(null);
  const [search, setSearch] = useState("");
  const debounced = useDebounce(search, 300);
  const [query, { loading, data }] = useLazyGeoQuery();
  useEffect(() => { query(debounced); }, [debounced, query]);
  const select = (result: Suggestion | null) => {
    const value = result == null ? null : { text: result.name, providerLocationId: result.geoLocationPath.at(-1)!.providerLocationId };
    setSaved(value);
    void fetch("/api/non-user-graphql?op=ApiSetFormValue", {
      method: "POST", body: JSON.stringify({ operationName: "ApiSetFormValue", variables: { path: "_systemfield_location", value } }),
    });
  };
  return <div className="_fieldEntry_1e3gg_28 ashby-application-form-field-entry" data-field-path="_systemfield_location">
    <label className="ashby-application-form-question-title" htmlFor="_systemfield_location">Where are you currently located?</label>
    <Autocomplete onSelect={select} selectedItemText={saved?.text} onSearch={setSearch} results={data} searchLoading={loading || debounced !== search} />
  </div>;
}

const operation = new Operation(() => location.href, () => {});
const adapter = createAdapter({ operation, profile: {}, getPublicJson: async () => ({ ok: false }) });
async function fill() {
  operation.start();
  try {
    const [field] = await adapter.read();
    const ok = await releaseAutomationFocus(document, () => adapter.fill(field!, params.get("answer") || "Jersey City, NJ, United States | Jersey City | NJ", null));
    // The fill is done once the site confirmed the save, as the runtime waits.
    const unconfirmed = await adapter.settle!();
    document.querySelector("#result")!.textContent = unconfirmed.length ? `unconfirmed: ${unconfirmed[0]!.error}` : String(ok);
  } catch (error) {
    document.querySelector("#result")!.textContent = `error: ${String(error)}`;
  } finally { operation.finish(); }
}

createRoot(document.querySelector("#root")!).render(<>
  <form onSubmit={event => event.preventDefault()}><LocationField /></form>
  <button onClick={fill}>Fill fixture</button><output id="result" />
</>);
