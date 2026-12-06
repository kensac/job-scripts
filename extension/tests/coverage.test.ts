import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRecipeSelectors } from "../adapters/recipe-selectors.js";

// Which reader the built extension starts on a page, for the URLs our
// sources ingest and the URLs their Apply buttons lead to. Every URL here
// was taken from production postings or followed from one in a browser;
// the comment says which. A pattern change that drops one of them drops
// every posting shaped like it.

const root = fileURLToPath(new URL("../", import.meta.url));
const manifest = JSON.parse(readFileSync(path.join(root, ".output/chrome-mv3/manifest.json"), "utf8"));
const recipes = new Map<string, { matches: string[]; urlsExcluded?: string[] }>();
for (const file of (existsSync(path.join(root, "adapters/recipes")) ? readdirSync(path.join(root, "adapters/recipes")) : []).filter(f => f.endsWith(".json"))) {
  const recipe = JSON.parse(readFileSync(path.join(root, "adapters/recipes", file), "utf8"));
  recipes.set(recipe.name.toLowerCase(), recipe);
}
for (const file of readdirSync(path.join(root, "adapters/tables")).filter(f => f.endsWith(".json"))) {
  const table = JSON.parse(readFileSync(path.join(root, "adapters/tables", file), "utf8"));
  recipes.set(table.system, { matches: table.pages, urlsExcluded: table.skip });
}
const { matchesPattern } = createRecipeSelectors({ sleep: async () => {}, checkpoint: async () => {} });

// Chrome's match pattern: scheme, then a host that is `*`, `*.domain`
// (the domain and every subdomain) or exact, then a glob over the path
// and query.
function chromeMatches(pattern: string, url: URL): boolean {
  const m = /^(\*|https?):\/\/([^/]*)(\/.*)$/.exec(pattern);
  if (!m) throw new Error(`not a match pattern: ${pattern}`);
  const [, scheme, host, glob] = m as unknown as [string, string, string, string];
  if (scheme !== "*" && `${scheme}:` !== url.protocol) return false;
  const h = url.hostname;
  if (host !== "*" && !(host.startsWith("*.") ? h === host.slice(2) || h.endsWith(host.slice(1)) : h === host)) return false;
  const re = new RegExp("^" + glob.split("*").map(s => s.replace(/[.+?^${}()|[\]\\]/g, "\\$&")).join(".*") + "$", "s");
  return re.test(url.pathname + url.search);
}

/** The readers the manifest starts on this URL and that accept it. */
function readersFor(href: string): string[] {
  const url = new URL(href);
  const names: string[] = [];
  for (const script of manifest.content_scripts as { js: string[]; matches: string[]; exclude_matches?: string[] }[]) {
    const name = /content-scripts\/(.+)\.js$/.exec(script.js[0]!)?.[1];
    // Not readers: the Ashby save observer, and the setup page bridge, which runs everywhere and does nothing off a setup page.
    if (!name || name === "ashby-save-observer" || name === "instance-bridge") continue;
    if (!script.matches.some(p => chromeMatches(p, url))) continue;
    if ((script.exclude_matches || []).some(p => chromeMatches(p, url))) continue;
    const recipe = recipes.get(name);
    if (recipe) {
      if (!recipe.matches.some(p => matchesPattern(p, href))) continue;
      if ((recipe.urlsExcluded || []).some(p => matchesPattern(p, href))) continue;
    }
    names.push(name);
  }
  return names;
}

const PAGES: [string, string | null, string][] = [
  // Postings as ingested, where the form is on the posting's own host.
  ["https://target.wd5.myworkdayjobs.com/targetcareers/job/10600-Firestone-Blvd-NorwalkCA-90650-7410/Guest-Advocate_R0000464318", "workday", "workday posting"],
  ["https://ejwl.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX/job/26136356", "oraclecloud", "oracle posting"],
  ["https://jobs.smartrecruiters.com/BoschGroup/744000162716687", "smartrecruiters", "smartrecruiters posting"],
  ["https://job-boards.greenhouse.io/graphcore/jobs/8908503002", "greenhouse", "greenhouse posting"],
  ["https://job-boards.anz.greenhouse.io/nimbushealth/jobs/4009798201", "greenhouse", "greenhouse ANZ posting"],
  ["https://jobs.ashbyhq.com/cognition/60ac2393-2727-4c88-953b-013e7bb418f8", "ashby", "ashby posting"],
  ["https://jobs.lever.co/zopa/4c6d6363-6243-45bc-b18a-3f4666e98c1c", "lever", "lever posting"],
  ["https://www.amazon.jobs/en/jobs/10589838", "amazon", "amazon posting"],
  ["https://jobs.apple.com/en-us/details/200693085-3278/software-engineer-data-solutions-ai-data-platforms", "apple", "apple posting"],
  ["https://apply.workable.com/flourishresearch/j/99EEB7ABB7/", "workable", "workable posting"],
  ["https://amsive.applytojob.com/apply/6KhPQix3OI/Manager-Measurement-CRO", "jazzhr", "jazzhr posting"],
  ["https://jobs.jobvite.com/internetbrands/job/o7n0AfwO", "jobvite", "jobvite posting"],
  ["https://recruiting.paylocity.com/Recruiting/Jobs/Details/4509002", "paylocity", "paylocity posting"],
  ["https://armstrongfluidtechnology.bamboohr.com/careers/945", "bamboohr", "bamboohr posting"],
  ["https://ats.rippling.com/rippling/jobs/8abb5fbe-86b0-4fab-a7be-d7c7d15e75d2", "rippling", "rippling posting"],
  ["https://jobs.dayforcehcm.com/en-US/hightower/CANDIDATEPORTAL/jobs/8864", "dayforcehcm", "dayforce posting"],
  ["https://app.trinethire.com/companies/632730-migway/jobs/109604-migway-is-hiring-otr-cdl-a-truck-drivers", "trinethire", "TriNet Hire posting, its form on the page"],
  ["https://job-boards.greenhouse.io/embed/job_app?for=roblox&validityToken=x&token=8447875", "greenhouse", "Roblox posting -> Greenhouse's embedded form"],
  ["https://iaziqy.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/UberCareers/jobs/preview/305046/apply/email?mode=location", "oraclecloud", "Uber posting (jobs.uber.com/en/jobs/305046) -> Oracle Cloud application"],
  ["https://careers.withwaymo.com/jobs/2027-summer-intern-phd-research-multimodal-llm-mountain-view-california-united-states?gh_jid=8418200", "waymo", "waymo posting, its form on the page"],
  ["https://koch.avature.net/en_US/careers/JobDetail/Atlanta-Georgia-Supply-Chain-Rotational-Program/195371", "avature", "avature posting"],
  ["https://starbucks.eightfold.ai/careers/job/481081932056", "eightfold", "eightfold posting"],
  ["https://career4.successfactors.com/sfcareer/jobreqcareer?jobId=131027&company=Hersheys", "successfactors", "successfactors portal posting"],
  ["https://career41.sapsf.com/sfcareer/jobreqcareer?jobId=3879&company=hcollp", "successfactors", "successfactors portal posting on SAP's newer domain"],
  ["https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=39d5c23b-0fcd-48c2-93a0-f957c9e1d465&jobId=24744", "adp2", "ADP posting"],
  ["https://careers-gdms.icims.com/jobs/81801/job", "icims", "iCIMS posting without a title slug"],
  ["https://careers-gdms.icims.com/jobs/81801/subcontracts-program-manager/job?in_iframe=1", "icims", "iCIMS posting frame"],
  ["https://careers-gdms.icims.com/jobs/search?ss=1", null, "iCIMS search results hold no form"],
  // Where an Apply button lands when it is not the posting's own host,
  // followed in a browser from the posting named.
  ["https://careers-uhsinc.icims.com/jobs/345721/login?in_iframe=1", "icims", "Jibe careers site (jobs.uhsinc.com/jobs/345721) -> iCIMS login frame"],
  ["https://career5.successfactors.eu/careers?company=capgemitecP3", "successfactors", "Career Site Builder (careers.capgemini.com) -> SuccessFactors application"],
  ["https://career4.successfactors.com/careers?company=cintasP2", "successfactors", "Career Site Builder (careers.cintas.com) -> SuccessFactors sign-in"],
  ["https://www.google.com/about/careers/applications/apply?jobId=CiUAL2FckewAWet5fADP_t9ncUggBNS1MfkaiZQsHwtJkB0qItbPEjsA9yzvgrDu5avWthjrIMCJ3V2vLm9LORTOwDcgMkJQaOY3v0O91O5fizBD-hMa7Ty9D32u6vufVTp5aQ%3D%3D_V2&loc=US", "google", "Google posting -> apply"],
  ["https://www.google.com/about/careers/applications/jobs/results/95108819129901766", "google", "Google posting: Apply moves to the form by in-page routing, so the reader must already be there"],
  ["https://jobs.dover.com/stacytuschl/49b3b20b-ccfc-493b-8985-a1158901501a?src=app", "dover", "app.dover.com/apply/... redirects here"],
  ["https://valero.taleo.net/careersection/application.jss?lang=en&type=1&csNo=2&portal=101430233&reqNo=314480", "taleo", "Taleo jobdetail.ftl -> application after sign-in"],
  ["https://careers.ibm.com/en_US/careers/JobDetail?jobId=126899", "ibm", "careers.ibm.com/careers/JobDetail redirects here"],
];

for (const [url, expected, note] of PAGES) test(`${note}: ${expected ?? "no reader"}`, () => {
  assert.deepEqual(readersFor(url), expected ? [expected] : []);
});
