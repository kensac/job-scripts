import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { createOpenedFrom } from "../runtime/opened-from";

function page(href: string, referrer: string) {
  const location = { href };
  return { win: { location } as unknown as Window, doc: { referrer } as Document, location };
}

test("a form reached by a real navigation was opened from its referrer", () => {
  // SmartRecruiters: "I'm interested" on the posting opens oneclick-ui.
  const { win, doc } = page(
    "https://jobs.smartrecruiters.com/oneclick-ui/company/Intelerad/publication/7131bdd4-3002-4bf5-a587-2ef4d4b1b409?dcr_ci=Intelerad",
    "https://jobs.smartrecruiters.com/Intelerad/744000164096079-senior-software-developer-java-agentic-ai-",
  );
  assert.equal(createOpenedFrom(win, doc)(), "https://jobs.smartrecruiters.com/Intelerad/744000164096079-senior-software-developer-java-agentic-ai-");
});

test("a form reached by in-page routing was opened from where the reader started", () => {
  // Google: the posting routes to apply/<uuid>/role without loading a page.
  const { win, doc, location } = page("https://www.google.com/about/careers/applications/jobs/results/95108819129901766", "https://www.google.com/");
  const openedFrom = createOpenedFrom(win, doc);
  location.href = "https://www.google.com/about/careers/applications/apply/0b6a2c9e-uuid/role";
  assert.equal(openedFrom(), "https://www.google.com/about/careers/applications/jobs/results/95108819129901766");
});

test("a page opened directly has no opener", () => {
  const { win, doc } = page("https://jobs.lever.co/acme/1/apply", "");
  assert.equal(createOpenedFrom(win, doc)(), null);
});

test("an opener longer than the API accepts is cut to its bound, keeping the posting", () => {
  // The bounds the API declares for it, on the resolve body and the context query.
  const api = JSON.parse(readFileSync(join(import.meta.dirname, "..", "..", "openapi.json"), "utf8"));
  const bounded = (schema: { anyOf: { maxLength?: number }[] }) => schema.anyOf.find((s) => s.maxLength)!.maxLength!;
  const max = bounded(api.components.schemas.ResolveBody.properties.opened_from);
  const query = api.paths["/v1/user/apply/context"].get.parameters.find((p: { name: string }) => p.name === "opened_from");
  assert.equal(bounded(query.schema), max);
  // A posting reached through a tracked link, and the form it opens.
  const posting = "https://jobs.smartrecruiters.com/Intelerad/744000164096079-senior-software-developer";
  const { win, doc } = page("https://jobs.smartrecruiters.com/oneclick-ui/company/Intelerad/publication/7131bdd4", `${posting}?state=${"s".repeat(max)}`);
  const opener = createOpenedFrom(win, doc)()!;
  assert.equal(opener.length, max);
  assert.ok(opener.startsWith(`${posting}?state=`));
});
