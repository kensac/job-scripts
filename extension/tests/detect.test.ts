import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { jsdomPage } from "./jsdom-page";
import { detectReader, watchForReader, type Detector } from "../runtime/detect";
import { createRecipeAdapter } from "../adapters/recipe.js";
import { createTableAdapter } from "../adapters/table.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const recipes = (existsSync(path.join(root, "adapters/recipes")) ? readdirSync(path.join(root, "adapters/recipes")) : []).filter(f => f.endsWith(".json"))
  .map(f => JSON.parse(readFileSync(path.join(root, "adapters/recipes", f), "utf8")));
const tables = readdirSync(path.join(root, "adapters/tables")).filter(f => f.endsWith(".json"))
  .map(f => JSON.parse(readFileSync(path.join(root, "adapters/tables", f), "utf8")));
// As scripts/entrypoints.mjs writes them: a table's CSS marks, a recipe's XPath ones.
const detectors: Detector[] = [
  ...tables.filter(t => t.marks?.length).map(t => ({ name: t.system, css: t.marks })),
  ...recipes.filter(r => r.embeddedPaths?.length).map(r => ({ name: r.name.toLowerCase(), marks: r.embeddedPaths })),
];
const recipe = (name: string) => recipes.find(r => r.name.toLowerCase() === name);
const table = (name: string) => tables.find(t => t.system === name);

// The marks as the employer-hosted pages serve them (2026-11-29), each
// beside the page's own unrelated markup.
const PAGES: [string, string, string, string | null][] = [
  ["Avature on jobs.siemens.com", "https://jobs.siemens.com/en_US/externaljobs/JobDetail/527022",
    '<head><meta name="avature.portal.id" content="144"><meta name="avature.portal.name" content="Siemens Careers Marketplace Global"><meta name="avature.portal.page" content="JobDetail"></head><body><h1>Job</h1></body>', "avature"],
  ["Eightfold on jobs.northropgrumman.com", "https://jobs.northropgrumman.com/careers/apply?pid=1340075425315",
    '<head><script type="text/javascript" src="https://static.vscdn.net/gen/i18n/i18n_override_ngc.com_en_a3d0268c.js?sri=1"></script></head><body><div id="pcsx" aria-hidden="true"></div><code id="pcsx-data" style="display:none;" data-nosnippet="" aria-hidden="true">{}</code><input type="email" name="email" id="auth-entry-email-input"></body>', "eightfold"],
  ["Eightfold's older careers app on portal.careers.hsbc.com", "https://portal.careers.hsbc.com/careers/job/563774612651471",
    '<head><script src="https://static.vscdn.net/sentry/5.29.2/bundle.tracing.min.js"></script></head><body><code id="smartApplyData" style="display:none">{}</code><button id="upload-resume-button">Upload resume</button></body>', "eightfold"],
  ["JazzHR on careers.intelligenesisllc.com", "https://careers.intelligenesisllc.com/apply/41iHqq544n/Computer-Network-Defense-Analyst-Level-2",
    '<body><form action="https://careers.intelligenesisllc.com/apply/41iHqq544n/Computer-Network-Defense-Analyst-Level-2" method="POST" data-test="form_submit_new_resume" id="form_submit_new_resume" enctype="multipart/form-data"><div id="resumator-application-form"><div class="resumator-resume-text" id="resumator-resume-upload"></div></div></form></body>', "jazzhr"],
  // A Career Site Builder job page sends Apply to SuccessFactors' own host
  // and carries none of these marks; neither does an ordinary page.
  ["SuccessFactors CSB job page", "https://careers.cintas.com/job/Renton/1435430200",
    '<head><script src="https://performancemanager4.successfactors.com/verp/vmod_v1/ui/extlib/jquery.js"></script></head><body><a href="/talentcommunity/apply/1435430200/?locale=en_US">Apply now</a></body>', null],
  ["an unrelated page", "https://example.com/", "<body><a href=\"/x\">Powered by something</a><form id=\"search\"></form></body>", null],
];

const page = (url: string, html: string) => jsdomPage(url, `<!doctype html><html>${html}</html>`);

for (const [label, url, html, expected] of PAGES) test(`detects ${expected ?? "no reader"}: ${label}`, async () => {
  const p = page(url, html);
  assert.equal(detectReader(detectors, p.document), expected);
  p.close();
});

test("a detected reader runs on the employer's host", async () => {
  for (const [, url, html, expected] of PAGES) {
    if (!expected) continue;
    const p = page(url, html);
    const adapter = table(expected) ? createTableAdapter(table(expected), p.context) : createRecipeAdapter([recipe(expected)], p.context);
    assert.equal(adapter?.host, expected, url);
    p.close();
  }
});

test("the watcher asks once, for marks that arrive after idle", async () => {
  const p = page("https://jobs.siemens.com/en_US/externaljobs/JobDetail/527022", "<head></head><body></body>");
  const window = p.window;
  const asked: string[] = [];
  watchForReader(detectors, name => asked.push(name), { doc: p.document, win: window as unknown as Window & typeof globalThis, recheckMs: 5, watchMs: 1000 });
  assert.deepEqual(asked, []);
  const meta = window.document.createElement("meta");
  meta.setAttribute("name", "avature.portal.id");
  window.document.head.appendChild(meta);
  window.document.body.appendChild(window.document.createElement("div"));
  await new Promise(resolve => setTimeout(resolve, 60));
  window.document.body.appendChild(window.document.createElement("div"));
  await new Promise(resolve => setTimeout(resolve, 60));
  assert.deepEqual(asked, ["avature"]);
  p.close();
});

test("the watcher leaves a frame a reader already owns", async () => {
  const p = page("https://jobs.siemens.com/", '<head><meta name="avature.portal.id" content="1"></head>');
  Reflect.set(p.window, Symbol.for("job-tracker.application-owner"), { hasAdapter: true });
  const asked: string[] = [];
  watchForReader(detectors, name => asked.push(name), { doc: p.document, win: p.window as unknown as Window & typeof globalThis, recheckMs: 5, watchMs: 100 });
  assert.deepEqual(asked, []);
  p.close();
});
