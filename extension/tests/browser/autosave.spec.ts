import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";

test("an isolated content-script world receives page-world save receipts", async ({ page }) => {
  await page.goto("/tests/extension/autosave.html?receipts=1");
  await expect(page.locator("#name")).toBeVisible();
  const client = await page.context().newCDPSession(page);
  const { frameTree } = await client.send("Page.getFrameTree");
  const { executionContextId } = await client.send("Page.createIsolatedWorld", { frameId: frameTree.frame.id, worldName: "extension-save-fixture" });
  await client.send("Runtime.evaluate", { contextId: executionContextId, expression: readFileSync(new URL("../../.output/isolated-fill.js", import.meta.url), "utf8") });
  const result = await client.send("Runtime.evaluate", { contextId: executionContextId, expression: "fillIsolatedFixture()", awaitPromise: true, returnByValue: true });
  expect(result.exceptionDetails).toBeUndefined();
  expect(result.result.value).toBe(true);
  await expect(page.locator("#name-saved")).toHaveText("Isolated Person");
  await client.detach();
});

test("visible values with rejected saves are shown as unconfirmed", async ({ page }) => {
  await page.goto("/tests/extension/autosave.html?receipts=1&refused=1");
  await page.getByRole("button", { name: "Autofill this page" }).click();
  await expect(page.getByText("Some fields could not be confirmed. Review these before submitting:")).toBeVisible({ timeout: 20000 });
  await expect(page.locator("#name")).toHaveValue("Alex Morgan");
  await expect(page.locator("#name-saved")).toBeEmpty();
});

test("Ashby's saves of different fields overlap, and every one is confirmed", async ({ page }) => {
  await page.goto("/tests/extension/autosave.html?receipts=1");
  await page.getByRole("button", { name: "Autofill this page" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-operation", "idle", { timeout: 20000 });
  // Three fields written within one 200 ms save, not one round trip each.
  await expect(page.locator("body")).toHaveAttribute("data-max-pending-saves", "3");
  await expect(page.locator("#name-saved")).toHaveText("Alex Morgan");
  await expect(page.locator("#email-saved")).toHaveText("alex@example.com");
  await expect(page.locator("#linkedin-saved")).toHaveText("https://linkedin.com/in/example");
  await expect(page.getByText("Some fields could not be confirmed")).toHaveCount(0);
});

const events = async (page: import("@playwright/test").Page): Promise<[string, number][]> =>
  JSON.parse(await page.locator("body").getAttribute("data-events") || "[]");
const at = (list: [string, number][], name: string) => {
  const found = list.find(([event]) => event === name);
  if (!found) throw new Error(`no ${name} in ${JSON.stringify(list)}`);
  return found[1];
};

test("the resume downloads and the model drafts while the rest is resolved and filled", async ({ page }) => {
  await page.goto("/tests/extension/autosave.html?receipts=1&ai=1&model-latency=1500&pdf-latency=300&resolve-latency=300");
  await page.getByRole("button", { name: "Autofill this page" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-operation", "idle", { timeout: 20000 });
  await expect(page.locator("#team-saved")).toHaveText("Platform");
  await expect(page.locator("#sponsor-saved")).toHaveText("No");
  const list = await events(page);
  // One call, for the one field nothing else answered: the sponsorship
  // question the profile answered is not the model's.
  expect(list.filter(([event]) => event.startsWith("suggest:") && event !== "suggest:answered")).toEqual([["suggest:team", expect.any(Number)]]);
  // The resume the panel's context named is downloaded beside the resolve,
  // and the model is asked the moment the resolve answers, before anything
  // is written.
  expect(at(list, "pdf:asked")).toBeLessThan(at(list, "resolve:answered"));
  expect(at(list, "suggest:team")).toBeLessThan(at(list, "saved:name"));
  // The rules' answers were saved while the model was still drafting, and
  // its answer landed after them.
  for (const field of ["name", "email", "linkedin", "sponsor"]) {
    expect(at(list, `saved:${field}`)).toBeLessThan(at(list, "suggest:answered"));
  }
  expect(at(list, "saved:team")).toBeGreaterThan(at(list, "suggest:answered"));
  // The whole fill took about the resolve and the model's latency, not
  // resolve, download, fill and model one after another.
  expect(at(list, "saved:team")).toBeLessThan(300 + 1500 + 1000);
});

test("a complete fill never clears asynchronously saved fields after a resume upload", async ({ page }) => {
  await page.goto("/tests/extension/autosave.html");
  await page.getByRole("button", { name: "Autofill this page" }).click();
  await expect(page.locator("#name-saved")).toHaveText("Alex Morgan");
  await expect(page.locator("body")).toHaveAttribute("data-operation", "idle", { timeout: 20000 });
  await expect(page.locator("#name")).toHaveValue("Alex Morgan");
  await expect(page.locator("#name-saved")).toHaveText("Alex Morgan");
  await expect(page.locator("#email-saved")).toHaveText("alex@example.com");
  await expect(page.locator("#linkedin-saved")).toHaveText("https://linkedin.com/in/example");
  expect(await page.locator("#resume").evaluate((input: HTMLInputElement) => input.files?.[0]?.name)).toBe("fixture.pdf");
  expect(await page.locator("body").getAttribute("data-blank-writes")).toBeNull();
});

test("choosing a radio far down the form does not scroll the page to it", async ({ page }) => {
  // A label's click focused its radio and scrolled MatX's form to its last
  // question, where the Submit button sent the panel to the other corner
  // (2026-12-08).
  await page.goto("/tests/extension/autosave.html?receipts=1&radios=1");
  await page.getByRole("button", { name: "Autofill this page" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-operation", "idle", { timeout: 20000 });
  await expect(page.getByLabel("Decline to self-identify")).toBeChecked();
  expect(await page.evaluate(() => scrollY)).toBe(0);
});
