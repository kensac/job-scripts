import { test, expect, type Page } from "@playwright/test";

const preview = "/tests/extension/panel-preview.html?reset=1";
const box = (page: Page, selector: string) => page.locator(selector).boundingBox();
const overlap = (a: { x: number; y: number; width: number; height: number }, b: typeof a) =>
  a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

test("the panel opens top right when nothing of the page's is there", async ({ page }) => {
  await page.goto(preview);
  await expect(page.locator("#jt-autofill")).toBeVisible();
  await expect(page.locator("#jt-apply")).toHaveAttribute("data-jt-side", "right");
});

test("the panel moves off the page's own Apply button", async ({ page }) => {
  await page.goto(preview + "&apply-top-right=1");
  await expect(page.locator("#jt-apply")).toHaveAttribute("data-jt-side", "left");
  const panel = (await box(page, "#jt-apply"))!;
  const apply = (await box(page, "#page-apply"))!;
  expect(overlap(panel, apply)).toBe(false);
  await page.getByRole("link", { name: "Apply for this job" }).click({ trial: true });
  await page.screenshot({ path: "test-results/screens/panel-moves-off-apply.png" });
});

test("the panel goes back when the page's button is gone and the window changes", async ({ page }) => {
  await page.goto(preview + "&apply-top-right=1");
  await expect(page.locator("#jt-apply")).toHaveAttribute("data-jt-side", "left");
  await page.evaluate(() => document.getElementById("page-apply")!.remove());
  await page.setViewportSize({ width: 1280, height: 700 });
  await expect(page.locator("#jt-apply")).toHaveAttribute("data-jt-side", "right");
});

test("the panel holds its corner while the page scrolls buttons past it", async ({ page }) => {
  await page.goto(preview + "&fields=40");
  await expect(page.locator("#jt-autofill")).toBeVisible();
  // A long form with a Continue down each side, as section actions are.
  await page.evaluate(() => {
    for (let i = 0; i < 12; i++) document.body.insertAdjacentHTML("beforeend", `<button style="position:absolute;top:${300 + i * 260}px;${i % 2 ? "left" : "right"}:40px">Continue</button>`);
  });
  const sides = new Set<string | null>();
  for (let y = 0; y < 3200; y += 80) {
    await page.evaluate((top) => scrollTo(0, top), y);
    await page.evaluate(() => new Promise(requestAnimationFrame));
    await page.evaluate(() => new Promise(requestAnimationFrame));
    sides.add(await page.locator("#jt-apply").getAttribute("data-jt-side"));
  }
  expect([...sides]).toEqual(["right"]);
});
