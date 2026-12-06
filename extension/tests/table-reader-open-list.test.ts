import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";

// Lists that draw their options only once opened, as Netflix's do: a click
// on the box draws the list a moment later, a pick redraws the options as
// new elements and the list goes about 50 ms after (measured live,
// 2026-12-06), and Escape draws them again and closes it after a while. The
// reader opens each list, matches the value against the options it drew,
// and picks; a list that offers nothing the value names is closed and its
// options left for the model.

const LISTS: Record<string, string[]> = {
  veteran: ["I am a protected veteran", "I am not a protected veteran", "I choose not to disclose"],
  disability: ["Yes", "No", "Prefer not to say"],
};

function form() {
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="f">' +
    Object.keys(LISTS).map((id) => `<div class="q"><label>${id}</label><input role="combobox" id="${id}"></div>`).join("") + "</form></body></html>");
  const doc = page.document;
  const draw = (id: string) => LISTS[id]!.map((o) => `<li role="option">${o}</li>`).join("");
  for (const id of Object.keys(LISTS)) {
    const input = doc.getElementById(id) as HTMLInputElement;
    input.addEventListener("click", () => setTimeout(() => doc.body.insertAdjacentHTML("beforeend", `<ul role="listbox" data-for="${id}">${draw(id)}</ul>`), 100));
    input.addEventListener("keydown", (e) => {
      if ((e as KeyboardEvent).key !== "Escape") return;
      const list = doc.querySelector(`[data-for="${id}"]`);
      if (!list) return;
      list.innerHTML = draw(id);
      setTimeout(() => list.remove(), 500);
    });
  }
  doc.addEventListener("click", (e) => {
    const option = (e.target as Element).closest('[role="option"]');
    if (!option) return;
    const list = option.closest("ul")!;
    const id = list.getAttribute("data-for")!;
    (doc.getElementById(id) as HTMLInputElement).value = option.textContent!;
    list.innerHTML = draw(id);
    setTimeout(() => list.remove(), 50);
  });
  const table = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], form: "#f", facts: [], questions: [{ box: ".q", label: "label", control: "input", picker: { option: 'ul[role="listbox"] [role="option"]' } }] };
  const adapter = createTableAdapter(table, page.context)!;
  const value = (id: string) => (doc.getElementById(id) as HTMLInputElement).value;
  const open = () => doc.querySelectorAll('[role="option"]').length;
  return { page, adapter, value, open };
}

test("a list opened just after another took a pick matches its own options", async () => {
  const { page, adapter, value, open } = form();
  const [veteran, disability] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(veteran!, "Decline to self-identify", null), true);
  assert.equal(await adapter.fill(disability!, "Decline to self-identify", null), true);
  page.operation.finish();
  assert.equal(value("veteran"), "I choose not to disclose");
  assert.equal(value("disability"), "Prefer not to say");
  assert.equal(adapter.current(disability!), "Prefer not to say");
  await page.operation.sleep(100);
  assert.equal(open(), 0, "a list was left open");
  page.close();
});

test("a list whose options name nothing is closed and its options left for the model", async () => {
  const { page, adapter, value, open } = form();
  const [veteran, disability] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(veteran!, "Decline to self-identify", null), true);
  assert.equal(await adapter.fill(disability!, "Purple", null), false);
  page.operation.finish();
  assert.equal(value("disability"), "");
  // Its own options, not the list before it, go to the model.
  assert.deepEqual((disability as { _seen?: string[] })._seen, LISTS.disability);
  assert.equal(open(), 0, "the unanswered list was left open");
  page.close();
});

test("a list drawn in the page all along offers the options it shows", async () => {
  const page = jsdomPage("https://demo.example/apply", '<!doctype html><html><body><form id="f"><div class="q"><label>State</label><button id="state" aria-haspopup="listbox">Choose</button>' +
    '<ul id="menu"><li role="option">Ohio</li><li role="option">Iowa</li></ul></div></form></body></html>');
  const doc = page.document;
  doc.getElementById("menu")!.addEventListener("click", (e) => { doc.getElementById("state")!.textContent = (e.target as Element).textContent; });
  const table = { system: "demo", label: "Demo", pages: ["https://demo.example/*"], form: "#f", facts: [], questions: [{ box: ".q", label: "label", control: "#state", picker: { option: "#menu [role=\"option\"]", empty: { text: "Choose" } } }] };
  const adapter = createTableAdapter(table, page.context)!;
  const [state] = await adapter.read();
  page.operation.start();
  assert.equal(await adapter.fill(state!, "Iowa", null), true);
  page.operation.finish();
  assert.equal(adapter.current(state!), "Iowa");
  page.close();
});
