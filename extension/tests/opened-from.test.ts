import { test } from "node:test";
import assert from "node:assert/strict";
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
