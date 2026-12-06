import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { jsdomPage } from "./jsdom-page";
import { createTableAdapter } from "../adapters/table.js";
import type { FormField } from "../adapters/types";

const root = fileURLToPath(new URL("../", import.meta.url));
const table = (system: string) => JSON.parse(readFileSync(path.join(root, "adapters/tables", `${system}.json`), "utf8"));
const fixture = (name: string) => readFileSync(path.join(root, "tests/fixtures", name), "utf8");
const byLabel = (fields: FormField[], start: string) => fields.find(f => f.label.startsWith(start))!;

// jobs.gusto.com/postings/noble-west-media-planner-.../applicants/new as
// served on 2026-12-06, scripts and styling removed.
const GUSTO_FORM = "https://jobs.gusto.com/postings/noble-west-media-planner-ee97c7b0-ffdd-4cbb-8e99-54b54ffe7205/applicants/new";

test("Gusto's table reads its facts, its employer questions and the cover letter it asks for", async () => {
  const page = jsdomPage(GUSTO_FORM, `<!doctype html><html><body>${fixture("gusto-noble-west.html")}</body></html>`);
  const adapter = createTableAdapter(table("gusto"), page.context)!;
  assert.equal(adapter.ready(), true);
  const fields = await adapter.read();
  assert.deepEqual(fields.filter(f => f.fact).map(f => f.fact), ["first_name", "middle_name", "last_name", "email", "phone", "resume"]);
  const link = byLabel(fields, "Provide a link to your LinkedIn profile");
  assert.deepEqual([link.kind, link.required], ["text", true]);
  const hubs = byLabel(fields, "Do you reside or plan to reside");
  assert.deepEqual([hubs.kind, hubs.options, hubs.required], ["select", ["Yes", "No"], true]);
  assert.equal(byLabel(fields, "Additional information").kind, "long");
  const cover = byLabel(fields, "Upload your cover letter");
  assert.deepEqual([cover.kind, cover.required], ["file", true]);
  assert.equal(new Set(fields.map(f => f.key)).size, fields.length);
  assert.ok(await adapter.fill(hubs, "No", null));
  assert.equal(adapter.current(hubs), "No");
  assert.equal(adapter.submitButton!()?.getAttribute("value"), "Submit your application");
  page.close();
});

test("Gusto's posting offers its application link and is not the form", () => {
  const page = jsdomPage("https://jobs.gusto.com/postings/noble-west-media-planner-ee97c7b0-ffdd-4cbb-8e99-54b54ffe7205", '<!doctype html><html><body><a href="/postings/noble-west-media-planner-ee97c7b0-ffdd-4cbb-8e99-54b54ffe7205/applicants/new">Apply for Media Planner</a></body></html>');
  const adapter = createTableAdapter(table("gusto"), page.context)!;
  assert.equal(adapter.ready(), false);
  assert.match(adapter.applyButton!()?.getAttribute("href") || "", /\/applicants\/new$/);
  page.close();
});
