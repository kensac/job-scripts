import { createAdapter } from "../../adapters/lever";
import { Operation } from "../../runtime/operation";
import { releaseAutomationFocus } from "../../runtime/focus";

// Lever's location question as jobs.lever.co serves it, read from its
// retrieveLocations.js on 2026-11-29. A keydown (other than the arrows and
// Enter) schedules a search 500 ms later; the search empties the results,
// shows the loading row, and on the response lists each place or shows
// "No location found". Until then the previous text's results stay on
// screen. A mousedown on a result fills the text and #selected-location;
// leaving the input with the list open empties both. No employer requests
// are made by this fixture.
const params = new URLSearchParams(location.search);
const latency = Number(params.get("latency") || 150);
const PLACES: Record<string, string[]> = {
  "Jersey City, NJ, United States": ["Jersey City, NJ, USA"],
  "Jersey City": ["Jersey City, NJ, USA", "Jersey City, Jersey City, USA"],
  Portland: ["Portland, OR, USA", "Portland, ME, USA"],
  NJ: ["NJ, USA"],
};

document.querySelector("#root")!.innerHTML = `<form id="application-form"><ul>
  <li class="application-question"><label><div class="application-label">Current location</div><div class="application-field">
    <input class="location-input" id="location-input" type="text" maxlength="100" name="location">
    <input id="selected-location" type="hidden" name="selectedLocation">
    <div class="dropdown-container" style="display: none"><div class="dropdown-results"></div>
      <div class="dropdown-no-results" style="display: none">No location found. Try entering a different location</div>
      <div class="dropdown-loading-results" style="display: none">Loading</div></div>
  </div></label></li></ul></form>`;
const input = document.querySelector<HTMLInputElement>("#location-input")!;
const selected = document.querySelector<HTMLInputElement>("#selected-location")!;
const results = document.querySelector<HTMLElement>(".dropdown-results")!;
const display = (selector: string, shown: boolean) => { document.querySelector<HTMLElement>(selector)!.style.display = shown ? "flex" : "none"; };
let searched: { name: string }[] | undefined;
const empty = () => { results.replaceChildren(); display(".dropdown-no-results", false); display(".dropdown-loading-results", false); searched = undefined; };
let timer: number | undefined;
function search() {
  empty();
  const text = input.value;
  if (!text) return;
  display(".dropdown-loading-results", true);
  document.body.dataset.searches = String(Number(document.body.dataset.searches || 0) + 1);
  setTimeout(() => {
    display(".dropdown-loading-results", false);
    // The geocoder's own order, which says nothing of where the person lives.
    const found = PLACES[text] || [];
    searched = (params.has("reverse") ? [...found].reverse() : found).map(name => ({ name }));
    searched.forEach((place, index) => results.insertAdjacentHTML("beforeend", `<div class="dropdown-location" id="location-${index}">${place.name}</div>`));
    if (!searched.length) display(".dropdown-no-results", true);
  }, latency);
}
input.addEventListener("input", () => display(".dropdown-container", true));
input.addEventListener("keydown", event => {
  if (["ArrowLeft", "ArrowRight", "ArrowDown", "ArrowUp", "Enter"].includes(event.key)) return;
  clearTimeout(timer);
  timer = window.setTimeout(search, 500);
});
input.addEventListener("blur", event => {
  if (!(event.target as Element).closest(".dropdown-location") && document.querySelector<HTMLElement>(".dropdown-container")!.style.display !== "none") {
    display(".dropdown-container", false);
    empty();
    input.value = "";
    selected.value = "";
  }
});
document.addEventListener("mousedown", event => {
  const option = (event.target as Element).closest?.(".dropdown-location");
  if (!option) return;
  display(".dropdown-container", false);
  input.value = option.textContent || "";
  selected.value = JSON.stringify(searched![Number(option.id.split("-")[1])]);
  empty();
});

const operation = new Operation(() => location.href, () => {});
const adapter = createAdapter({ operation, profile: {}, getPublicJson: async () => ({ ok: false }) });
document.querySelector("#fill")!.addEventListener("click", async () => {
  operation.start();
  try {
    const [field] = await adapter.read();
    const ok = await releaseAutomationFocus(document, () => adapter.fill(field!, params.get("answer") || "Jersey City, NJ, United States | Jersey City | NJ", null));
    document.querySelector("#result")!.textContent = String(ok);
  } catch (error) {
    document.querySelector("#result")!.textContent = `error: ${String(error)}`;
  } finally { operation.finish(); }
});
