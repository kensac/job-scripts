import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table } from "./table-helpers";

// What the table fills. Paylocity
// (`recruiting.paylocity.com/Recruiting/Jobs/Apply/<id>`): the resume,
// including the upload some employers ask for before the form, the personal
// details, the country and state lists, the work history and education rows,
// one profile row per row, and the first page's lists and choices. On the
// posting page the panel offers the Apply button. Its state list holds only
// the codes, and an unanswered list reads "--".

const APPLY = "https://recruiting.paylocity.com/Recruiting/Jobs/Apply/4712339";

// The state list and the SMS question as recruiting.paylocity.com/Recruiting/
// Jobs/Apply/4712339 drew them on 2026-12-06, reduced to what the table reads.
function paylocityPage() {
  const page = jsdomPage(APPLY, `<!doctype html><html><body>
    <div class="form-group form-required"><label><span>We may use SMS during the hiring process. Do you give us permission to text you?</span></label>
      <div class="rw-dropdownlist rw-widget" role="combobox" aria-owns="info.smsOptedIn__listbox"><span class="rw-select"></span><div class="rw-input">--</div></div>
      <ul class="rw-list" role="listbox" id="info.smsOptedIn__listbox" hidden><li role="option">Yes</li><li role="option">No</li></ul></div>
    <div id="public-site-address-us-state-select-wrapper"><div class="input-select-input-single-value">Select a state</div><input id="public-site-address-us-state" type="text"></div>
    <div id="public-site-address-us-state-dropdown-list-container"></div>
  </body></html>`);
  const doc = page.document;
  const sms = doc.querySelector("[role=combobox]")!;
  const smsList = doc.querySelector("ul.rw-list") as HTMLElement;
  sms.addEventListener("click", () => { smsList.hidden = false; });
  for (const li of smsList.querySelectorAll("li")) li.addEventListener("click", () => { sms.querySelector(".rw-input")!.textContent = li.textContent; smsList.hidden = true; });
  const input = doc.getElementById("public-site-address-us-state") as HTMLInputElement;
  const wrapper = doc.getElementById("public-site-address-us-state-select-wrapper")!;
  const list = doc.getElementById("public-site-address-us-state-dropdown-list-container")!;
  input.addEventListener("input", () => {
    list.innerHTML = "";
    ["IA", "ID", "IL", "IN"].filter(c => c.startsWith(input.value.toUpperCase())).forEach((code, i) => {
      const row = doc.createElement("div");
      row.id = `public-site-address-us-state-select-row-${i}`;
      row.textContent = code;
      row.addEventListener("click", () => {
        wrapper.querySelector(".input-select-input-single-value")!.textContent = code;
        if (!wrapper.querySelector("i")) wrapper.insertAdjacentHTML("beforeend", '<i aria-label="delete"></i>');
        list.innerHTML = "";
      });
      list.append(row);
    });
  });
  return page;
}

test("Paylocity's state list takes the state's code, and its SMS list on \"--\" is unanswered", async () => {
  const page = paylocityPage();
  const adapter = createTableAdapter(table("paylocity"), page.context)!;
  const fields = await adapter.read();
  const state = fields.find(f => f.fact === "state")!;
  const sms = fields.find(f => f.label.startsWith("We may use SMS"))!;
  assert.equal(adapter.current(state), "");
  assert.equal(adapter.current(sms), "");
  assert.equal(sms.required, true);
  page.operation.start();
  assert.equal(await adapter.fill(state, "Illinois | IL", null), true);
  assert.equal(await adapter.fill(sms, "Yes", null), true);
  page.operation.finish();
  assert.equal(adapter.current(state), "IL");
  assert.equal(adapter.current(sms), "Yes");
  page.close();
});
