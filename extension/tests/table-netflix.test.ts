import { test } from "node:test";
import assert from "node:assert/strict";
import { createTableAdapter } from "../adapters/table.js";
import { jsdomPage } from "./jsdom-page";
import { table, fixture, byLabel } from "./table-helpers";

// What the table fills. Netflix (`explore.jobs.netflix.net/careers/apply?pid=<id>`,
// reached from the posting's Apply Now, which the panel offers): the resume,
// the contact details with the dialing code and country lists, the LinkedIn
// box ("URL (LinkedIn, Github, Portfolio)"), the self-identification choices
// and lists for the US, UK and Singapore forms, and every other row as a
// question by its own label: Netflix's yes or no lists (sponsorship, past or
// contract work), the sexual orientation and transgender questions, the
// work samples upload. Netflix asks "I Acknowledge" to its candidate privacy
// statement before it takes the resume: the table's `confirm` gives it, as a
// fill gives any consent. It then reads the resume into the contact rows
// (`busy` is its drop zone's `.upload-disabled`, 1.7 s live), and the fill
// goes on from there. Its lists draw their options only once open: the fill
// opens each and matches the value against what it drew ("I choose not to
// disclose" for a declined answer). A list that offers nothing the value
// names is closed, and its options go to the model with the value.

const APPLY = "https://explore.jobs.netflix.net/careers/apply?pid=790319901209";

test("Netflix's table reads its facts, its self-identification and its questions", async () => {
  const page = jsdomPage(APPLY, fixture("netflix-apply.html"));
  const adapter = createTableAdapter(table("netflix"), page.context)!;
  assert.equal(adapter.host, "netflix");
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact),
    ["resume", "email", "first_name", "last_name", "phone_country", "phone_digits", "country", "city", "gender", "ethnicity", "veteran", "disability", "linkedin"]);
  const gender = fields.find(f => f.fact === "gender")!;
  assert.deepEqual([gender.kind, gender.required], ["multiselect", true]);
  assert.ok(gender.options.includes("I choose not to disclose"), gender.options.join(" | "));
  for (const fact of ["phone_country", "country", "veteran", "disability"]) assert.equal(fields.find(f => f.fact === fact)!.kind, "select", fact);
  const sponsorship = byLabel(fields, "Do you require sponsorship");
  assert.deepEqual([sponsorship.kind, sponsorship.required], ["select", true]);
  assert.deepEqual([byLabel(fields, "Which sexual orientations").kind, byLabel(fields, "Are you a person of transgender").kind], ["multiselect", "select"]);
  assert.equal(byLabel(fields, "If applicable, please provide relevant work samples").kind, "file");
  // The resume's own drop zone is the fact's, not a question.
  assert.equal(fields.filter(f => f.kind === "file").length, 2);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  assert.equal(adapter.submitButton()?.getAttribute("data-test-id"), "submitApplicationButton");
  page.close();
});

test("Netflix's posting page offers its Apply Now and is not the form", () => {
  const page = jsdomPage("https://explore.jobs.netflix.net/careers/job/790319901209", '<!doctype html><html><body><h1>Program Manager</h1><button role="link" data-test-id="apply-button">Apply Now</button></body></html>');
  const adapter = createTableAdapter(table("netflix"), page.context)!;
  assert.equal(adapter.ready(), false);
  assert.equal(adapter.applyButton!()?.getAttribute("data-test-id"), "apply-button");
  page.close();
});

// The self-identification lists as Netflix draws them once opened
// (tests/fixtures/netflix-self-id-lists.html), on its form's own boxes: the
// list comes a moment after the click, a pick redraws its options and the
// list goes about 50 ms later, and Escape closes it (live, 2026-12-06).
function selfIdLists(doc: Document) {
  const lists = Object.fromEntries([...fixture("netflix-self-id-lists.html").matchAll(/<!-- (\w+) -->\n(<ul.*)/g)].map(([, q, list]) => [q!, list!]));
  const box = (q: string) => doc.querySelector(`[data-test-id="Self_ID_Questions_US_${q}"] input[role="combobox"]`) as HTMLInputElement;
  for (const q of ["military", "disability"]) {
    box(q).addEventListener("click", () => setTimeout(() => doc.body.insertAdjacentHTML("beforeend", lists[q]!.replace("<ul ", `<ul data-for="${q}" `)), 100));
    box(q).addEventListener("keydown", (e) => { if ((e as KeyboardEvent).key === "Escape") setTimeout(() => doc.querySelector(`[data-for="${q}"]`)?.remove(), 500); });
  }
  doc.addEventListener("click", (e) => {
    const option = (e.target as Element).closest('[role="option"]');
    if (!option) return;
    const list = option.closest("ul")!;
    box(list.getAttribute("data-for")!).value = option.textContent!;
    list.innerHTML = list.innerHTML;
    setTimeout(() => list.remove(), 50);
  });
  return box;
}

test("Netflix's veteran and disability lists take a declined answer from the options they draw", async () => {
  const page = jsdomPage(APPLY, fixture("netflix-apply.html"));
  const box = selfIdLists(page.document);
  const adapter = createTableAdapter(table("netflix"), page.context)!;
  const fields = await adapter.read();
  const veteran = fields.find(f => f.fact === "veteran")!;
  const disability = fields.find(f => f.fact === "disability")!;
  assert.deepEqual([veteran.options, disability.options], [[], []], "the lists show no options until opened");
  page.operation.start();
  assert.equal(await adapter.fill(veteran, "Decline to self-identify", null), true);
  assert.equal(await adapter.fill(disability, "Decline to self-identify", null), true);
  page.operation.finish();
  assert.deepEqual([box("military").value, box("disability").value], ["I choose not to disclose", "I choose not to disclose"]);
  assert.equal(adapter.current(disability), "I choose not to disclose");
  page.close();
});

test("A Netflix list that names nothing the value is is closed and left for the model", async () => {
  const page = jsdomPage(APPLY, fixture("netflix-apply.html"));
  const box = selfIdLists(page.document);
  const adapter = createTableAdapter(table("netflix"), page.context)!;
  const fields = await adapter.read();
  const veteran = fields.find(f => f.fact === "veteran")!;
  const disability = fields.find(f => f.fact === "disability")!;
  page.operation.start();
  assert.equal(await adapter.fill(veteran, "Decline to self-identify", null), true);
  assert.equal(await adapter.fill(disability, "Purple", null), false);
  page.operation.finish();
  assert.equal(box("disability").value, "");
  assert.deepEqual((disability as { _seen?: string[] })._seen, ["I choose not to disclose", "No", "Yes"]);
  assert.equal(page.document.querySelectorAll('[role="option"]').length, 0, "the list was left open");
  page.close();
});
