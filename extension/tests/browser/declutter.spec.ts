import { test, expect, type Page } from "@playwright/test";

// A 40-field form: 34 more after the preview's six, two required and two
// optional left blank, beside the preview's own blank portfolio and resume.
const long = "/tests/extension/panel-preview.html?reset=1&fields=40";
const panel = (page: Page) => page.locator("#jt-apply");

async function fill(page: Page, extra = "") {
  await page.goto(long + extra);
  await page.locator("#jt-autofill").click();
  await expect(page.getByRole("region", { name: "Fields needing attention" })).toBeVisible();
}

for (const theme of ["light", "dark"]) test(`${theme}: after a fill the panel leads with what needs the person`, async ({ page }) => {
  await fill(page, `&theme=${theme}`);
  const needs = page.getByRole("region", { name: "Fields needing attention" });
  await expect(needs.getByRole("group", { name: "Required and blank" }).getByRole("button")).toHaveCount(2);
  await expect(needs.getByRole("group", { name: "Files to attach" }).getByRole("button")).toHaveCount(1);
  await expect(needs.getByRole("group", { name: "Optional and blank" }).getByRole("button")).toHaveCount(3);
  // The 34 answers that took are one line, not 34 cards.
  const filled = page.getByText("34 filled", { exact: true });
  await expect(filled).toBeVisible();
  await expect(page.locator(".answer-card:visible")).toHaveCount(0);
  // What needs the person is above the fold: the checklist starts within
  // the panel's first screen.
  const top = await needs.evaluate((el) => el.getBoundingClientRect().top);
  expect(top).toBeLessThan(500);
  await panel(page).screenshot({ path: `test-results/screens/declutter-${theme}.png` });
  await filled.click();
  await expect(page.locator(".answer-card:visible")).toHaveCount(40);
  await panel(page).screenshot({ path: `test-results/screens/declutter-open-${theme}.png` });
});

test("the filled list stays open across a repaint once opened", async ({ page }) => {
  await fill(page);
  await page.getByText("34 filled", { exact: true }).click();
  await page.locator("#jt-again").click();
  await expect(page.locator("#jt-again")).toBeEnabled();
  await expect(page.locator(".answer-card:visible").first()).toBeVisible();
});

test("the filled list opens from the keyboard", async ({ page }) => {
  await fill(page);
  await page.locator(".filled-list > summary").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("searchbox", { name: "Search application answers" })).toBeVisible();
});

test("paused, Resume and Stop sit in the header, in view and minimised", async ({ page }) => {
  await page.goto(long + "&slow=1");
  await page.locator("#jt-autofill").click();
  await page.getByRole("button", { name: "Pause autofill" }).click();
  const bar = page.locator(".head .operation-controls");
  await expect(bar).toContainText("Autofill paused");
  await expect(bar.getByRole("button", { name: "Resume autofill" })).toBeVisible();
  await expect(bar.getByRole("button", { name: "Stop autofill" })).toBeVisible();
  await panel(page).screenshot({ path: "test-results/screens/declutter-paused-light.png" });
  await page.getByRole("button", { name: "Minimise panel" }).click();
  await expect(bar.getByRole("button", { name: "Resume autofill" })).toBeVisible();
  await panel(page).screenshot({ path: "test-results/screens/declutter-paused-minimised.png" });
  const box = (await panel(page).boundingBox())!;
  expect(box.height).toBeLessThan(160);
  await bar.getByRole("button", { name: "Stop autofill" }).click();
});

test("minimised is remembered for the tab, and Escape minimises", async ({ page, context }) => {
  await fill(page);
  await page.locator(".filled-list > summary").focus();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Expand panel" })).toBeVisible();
  // The same tab, a later page of the form (no ?reset, which clears the tab's storage).
  await page.goto("/tests/extension/panel-preview.html?fields=40");
  await expect(page.getByRole("button", { name: "Expand panel" })).toBeVisible();
  const other = await context.newPage();
  await other.goto("/tests/extension/panel-preview.html?fields=40");
  await expect(other.getByRole("button", { name: "Minimise panel" })).toBeVisible();
});

test("Escape inside a text box belongs to the box", async ({ page }) => {
  await fill(page);
  await page.getByText("34 filled", { exact: true }).click();
  await page.getByRole("searchbox", { name: "Search application answers" }).focus();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Minimise panel" })).toBeVisible();
});
