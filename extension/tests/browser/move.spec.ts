import { test, expect, type Page } from "@playwright/test";

const preview = "/tests/extension/panel-preview.html?reset=1";
const panel = (page: Page) => page.locator("#jt-apply");
const grip = (page: Page) => page.getByRole("button", { name: "Move panel" });
const box = async (page: Page) => (await panel(page).boundingBox())!;

async function dragBy(page: Page, dx: number, dy: number, hold?: (page: Page) => Promise<void>) {
  const g = (await grip(page).boundingBox())!;
  const x = g.x + g.width / 2;
  const y = g.y + g.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let i = 1; i <= 10; i++) await page.mouse.move(x + (dx * i) / 10, y + (dy * i) / 10);
  if (hold) await hold(page);
  await page.mouse.up();
}

test("the panel drags by its grip and stays where it was put across a repaint", async ({ page }) => {
  await page.goto(preview);
  await expect(page.locator("#jt-autofill")).toBeVisible();
  const before = await box(page);
  await dragBy(page, -400, 60);
  const after = await box(page);
  expect(Math.round(after.x - before.x)).toBe(-400);
  expect(Math.round(after.y - before.y)).toBe(60);
  await page.locator("#jt-autofill").click();
  await expect(page.locator("#jt-again")).toBeVisible();
  const repainted = await box(page);
  expect(Math.round(repainted.x)).toBe(Math.round(after.x));
});

for (const theme of ["light", "dark"]) test(`${theme}: a drag near an edge shows where it will snap, then snaps there`, async ({ page }) => {
  await page.goto(preview + `&theme=${theme}`);
  await expect(page.locator("#jt-autofill")).toBeVisible();
  const start = await box(page);
  await dragBy(page, -(start.x - 20), 100, async (p) => {
    await expect(p.locator(".jt-ghost")).toBeVisible();
    await p.screenshot({ path: `test-results/screens/move-snap-${theme}.png` });
  });
  await expect(page.locator(".jt-ghost")).toBeHidden();
  expect(Math.round((await box(page)).x)).toBe(16);
});

test("arrow keys on the grip move the panel and say where it went", async ({ page }) => {
  await page.goto(preview);
  await expect(page.locator("#jt-autofill")).toBeVisible();
  const before = await box(page);
  await grip(page).focus();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("Shift+ArrowDown");
  const after = await box(page);
  expect(Math.round(after.x - before.x)).toBe(-10);
  expect(Math.round(after.y - before.y)).toBe(60);
  await expect(page.locator(".jt-sr")).toContainText(/Panel moved to the (top|bottom) right\./);
});

test("a placed panel stays on screen when the window shrinks", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(preview);
  await expect(page.locator("#jt-autofill")).toBeVisible();
  await dragBy(page, -500, 200);
  await page.setViewportSize({ width: 700, height: 500 });
  await expect.poll(async () => {
    const b = await box(page);
    return b.x >= 0 && b.y >= 0 && b.x + b.width <= 700 && b.y + b.height <= 500 + 1;
  }).toBe(true);
});

test("a position is kept across reloads, for the tab and for the site, until reset", async ({ page, context }) => {
  await page.goto(preview);
  await expect(page.locator("#jt-autofill")).toBeVisible();
  await dragBy(page, -600, 120);
  const placed = await box(page);
  await page.goto("/tests/extension/panel-preview.html");
  await expect(page.locator("#jt-autofill")).toBeVisible();
  await expect.poll(async () => Math.round((await box(page)).x)).toBe(Math.round(placed.x));
  // Another tab on the same site opens where the panel was last put.
  const other = await context.newPage();
  await other.goto("/tests/extension/panel-preview.html");
  await expect(other.locator("#jt-autofill")).toBeVisible();
  await expect.poll(async () => Math.round((await other.locator("#jt-apply").boundingBox())!.x)).toBe(Math.round(placed.x));
  await page.getByRole("button", { name: "Reset panel position" }).click();
  await expect(panel(page)).not.toHaveAttribute("data-jt-placed", "true");
  await expect(panel(page)).toHaveAttribute("data-jt-side", "right");
});

for (const theme of ["light", "dark"]) test(`${theme}: the panel tucks aside from a field it covers, and comes back`, async ({ page }) => {
  await page.goto(preview + `&theme=${theme}`);
  await expect(page.locator("#jt-autofill")).toBeVisible();
  // Over the form's first field.
  const name = (await page.locator("#name").boundingBox())!;
  const start = await box(page);
  await dragBy(page, name.x + 40 - start.x, name.y - 40 - start.y);
  // The person tabs into the next field and straight back, both under the
  // panel, the pointer away. The second press lands while the panel is still
  // sliding aside.
  await page.mouse.move(1270, 710);
  await page.locator("#name").evaluate((el: HTMLElement) => el.focus());
  await page.keyboard.press("Tab");
  await expect(page.locator("#email")).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(page.locator("#name")).toBeFocused();
  await expect(panel(page)).toHaveClass(/tucked/);
  await expect(page.locator(".jt-sr")).toContainText("Panel tucked aside");
  await expect.poll(async () => { const b = await box(page); return b.x + b.width; }).toBeLessThanOrEqual(40);
  const tucked = await box(page);
  await page.screenshot({ path: `test-results/screens/move-tucked-${theme}.png` });
  await page.mouse.move(tucked.x + tucked.width - 10, tucked.y + 100, { steps: 5 });
  await expect(panel(page)).not.toHaveClass(/tucked/);
});

test("the minimised pill drags by the same grip", async ({ page }) => {
  await page.goto(preview);
  await page.getByRole("button", { name: "Minimise panel" }).click();
  const before = await box(page);
  await dragBy(page, -300, 300);
  const after = await box(page);
  expect(Math.round(after.x - before.x)).toBe(-300);
  expect(Math.round(after.y - before.y)).toBe(300);
});

test("the fill focusing a field under the panel does not tuck it", async ({ page }) => {
  await page.goto(preview);
  await expect(page.locator("#jt-autofill")).toBeVisible();
  const name = (await page.locator("#name").boundingBox())!;
  const start = await box(page);
  await dragBy(page, name.x + 40 - start.x, name.y - 40 - start.y);
  await page.mouse.move(1270, 710);
  await page.waitForTimeout(600);
  // A reader focuses each control it types into, with no press or key of the person's.
  await page.locator("#email").evaluate((el: HTMLElement) => el.focus({ preventScroll: true }));
  await page.waitForTimeout(300);
  await expect(panel(page)).not.toHaveClass(/tucked/);
});
