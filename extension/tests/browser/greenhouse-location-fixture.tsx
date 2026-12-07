import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { createAdapter } from "../../adapters/greenhouse";
import { Operation } from "../../runtime/operation";
import { releaseAutomationFocus } from "../../runtime/focus";

// Greenhouse's location question as job-boards.greenhouse.io builds it,
// read from its bundle on 2026-11-29 (component za over react-select, and
// the geocoder client's results(), which debounces with clearTimeout so a
// superseded search never answers). Typing sets the select's text; a
// passive effect starts the search, which shows the loading indicator until
// the places arrive. The menu keeps the last search's places meanwhile, and
// react-select lists only places whose name contains the typed text.
// Choosing a place clears the text, resolves the place asynchronously, and
// shows its name as the value. A press on the control toggles the menu. No requests leave this fixture.
const params = new URLSearchParams(location.search);
const latency = Number(params.get("latency") || 150);
const PLACES: Record<string, string[]> = {
  "Jersey City, NJ, United States": ["Jersey City, New Jersey, United States", "Jersey City, Wisconsin, United States"],
  "Jersey City": ["Jersey City, New Jersey, United States", "Jersey City, Wisconsin, United States"],
  "Jersey City, New Jersey, United States": ["Jersey City, New Jersey, United States", "Jersey City, Wisconsin, United States"],
  NJ: ["Njeru, Buikwe, Uganda", "Njombe, Tanzania"],
  Portland: ["Portland, Oregon, United States", "Portland, Maine, United States", "Portland, Victoria, Australia"],
};
type Place = { label: string; value: string };

let timer: number | undefined;
function results(text: string): Promise<Place[]> {
  clearTimeout(timer);
  return new Promise(resolve => {
    timer = window.setTimeout(() => {
      document.body.dataset.searches = String(Number(document.body.dataset.searches || 0) + 1);
      const found = PLACES[text] || [];
      // The geocoder's own order, which says nothing of where the person lives.
      const ordered = params.has("reverse") ? [...found].reverse() : found;
      setTimeout(() => resolve(ordered.map(label => ({ label, value: label }))), latency);
    }, 300);
  });
}

function LocationSelect() {
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [options, setOptions] = useState<Place[]>([]);
  const [selected, setSelected] = useState<Place | undefined>();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const find = useCallback(async (value: string) => {
    setLoading(true);
    setOptions(await results(value));
    setLoading(false);
  }, []);
  useEffect(() => { if (search) void find(search); }, [search, find]);
  const visible = options.filter(option => option.label.toLowerCase().includes(text.trim().toLowerCase()));
  const choose = (option: Place) => {
    setOpen(false);
    setText("");
    setSearch("");
    void Promise.resolve(option).then(place => setSelected(place));
  };
  return <div className="select-shell">
    <div className="select__control" onMouseDown={event => {
      // react-select: a press on the control toggles the menu, except on its text.
      if (event.target === input.current) return;
      if (open) setOpen(false); else { setOpen(true); input.current?.focus(); }
    }}>
      <div className="select__value-container">
        {selected && !text && <div className="select__single-value">{selected.label}</div>}
        <input ref={input} id="candidate-location" className="select__input" role="combobox" aria-expanded={open} value={text}
          onChange={event => { setText(event.target.value); setOpen(true); setSearch(event.target.value); }}
          onBlur={() => { setOpen(false); setText(""); }} />
      </div>
      <div className="select__indicators">{loading && <span className="select__loading-indicator">...</span>}</div>
    </div>
    {open && <div className="select__menu">
      {visible.length
        ? visible.map((option, index) => <div key={option.value} id={`react-select-candidate-location-option-${index}`} className="select__option"
          onClick={() => choose(option)}>{option.label}</div>)
        : loading && <div className="select__menu-notice--loading select__menu-notice">Loading...</div>}
    </div>}
  </div>;
}

const operation = new Operation(() => location.href, () => {});
// The profile the fill carries, when the test gives one ("Jersey City,NJ,US").
const home = params.get("profile")?.split(",") || [];
const profile: Record<string, string> = home.length ? { city: home[0]!, state: home[1] || "", country: home[2] || "" } : {};
const adapter = createAdapter({ operation, profile, getPublicJson: async () => ({ ok: false }) });
async function fill() {
  operation.start();
  try {
    const field = (await adapter.read()).find(f => f.key === "location")!;
    const ok = await releaseAutomationFocus(document, () => adapter.fill(field, params.get("answer") || "Jersey City, NJ, United States | Jersey City | NJ", null));
    document.querySelector("#result")!.textContent = String(ok);
    document.querySelector("#current")!.textContent = adapter.current(field);
  } catch (error) {
    document.querySelector("#result")!.textContent = `error: ${String(error)}`;
  } finally { operation.finish(); }
}

createRoot(document.querySelector("#root")!).render(<>
  <form id="application-form" onSubmit={event => event.preventDefault()}>
    <label htmlFor="candidate-location">Location (City)</label>
    <LocationSelect />
  </form>
  <button onClick={fill}>Fill fixture</button><output id="result" /><output id="current" />
</>);
