import { test, expect } from "@playwright/test";

const preview = "/tests/extension/panel-preview.html?reset=1";

test("the heading carries the posting's pay, places and age", async ({ page }) => {
  await page.goto(preview);
  const facts = page.getByLabel("Posting facts");
  await expect(facts).toContainText("$140K–$175K a year");
  await expect(facts).toContainText("New York, NY · Remote (US)");
  await expect(facts).toContainText("Posted 3 days ago");
  await expect(page.getByLabel("Posting closed")).toHaveCount(0);
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/panel-facts-light.png" });
});

test("a posting the closed check found closed says so before Autofill", async ({ page }) => {
  await page.goto(preview + "&closed=1&theme=dark");
  await expect(page.getByLabel("Posting closed")).toContainText("found this posting closed");
  await expect(page.locator("#jt-autofill")).toBeVisible();
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/panel-closed-dark.png" });
});

test("an ended session is said when the panel opens, with a sign-in link", async ({ page }) => {
  await page.goto(preview + "&context=signin");
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("Your Job Tracker session has ended.");
  await expect(alert.getByRole("link", { name: "Sign in to Job Tracker" })).toHaveAttribute("href", "https://tracker.example");
  await expect(page.getByText(/Could not read your profile/)).toHaveCount(0);
});

test("a refused access token says to reconnect when the panel opens, linking the setup page", async ({ page }) => {
  await page.goto(preview + "&context=reconnect");
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("no longer accepts this extension's access token");
  await expect(alert.getByRole("link", { name: "Reconnect on the Set up the extension page" })).toHaveAttribute("href", "https://tracker.example/extension");
  await expect(page.getByText(/Could not read your profile/)).toHaveCount(0);
});

test("an extension paired with nothing says how to pair when the panel opens", async ({ page }) => {
  await page.goto(preview + "&context=unconnected");
  await expect(page.getByRole("alert")).toContainText("Not connected to a Job Tracker.");
  await expect(page.getByText(/Could not read your profile/)).toHaveCount(0);
});

test("a failed context read is not a sign-in", async ({ page }) => {
  await page.goto(preview + "&context=error");
  await expect(page.getByText(/Could not read your profile, answers and drafts/)).toBeVisible();
  await expect(page.getByText(/session has ended/)).toHaveCount(0);
});

test("a page that is not on the board shows no posting facts", async ({ page }) => {
  await page.goto(preview + "&state=empty");
  await expect(page.getByText("not on your board")).toBeVisible();
  await expect(page.getByLabel("Posting facts")).toHaveCount(0);
});
