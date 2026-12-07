import { test, expect } from "@playwright/test";

const fixture = "/tests/extension/lever-location.html";

test("Lever's location search runs and its result is selected, not just typed", async ({ page }) => {
  await page.goto(fixture);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(page.locator("#location-input")).toHaveValue("Jersey City, NJ, USA");
  await expect(page.locator("#selected-location")).toHaveValue(JSON.stringify({ name: "Jersey City, NJ, USA" }));
});

test("an alternative Lever finds nothing for moves on to the next one", async ({ page }) => {
  // "Atlantis" finds nothing. Until the next text's search runs, the list
  // still says "No location found" from the last one.
  await page.goto(`${fixture}?answer=${encodeURIComponent("Atlantis | NJ")}`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(page.locator("#selected-location")).toHaveValue(JSON.stringify({ name: "NJ, USA" }));
});

test("a place Lever does not know is reported unfilled, not left as typed text", async ({ page }) => {
  await page.goto(`${fixture}?answer=Atlantis&latency=1500`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("false", { timeout: 20000 });
  await expect(page.locator("#selected-location")).toHaveValue("");
});

test("the person's place is chosen among Lever's results, not the first one", async ({ page }) => {
  await page.goto(`${fixture}?answer=${encodeURIComponent("Portland, ME, United States | Portland | ME")}`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(page.locator("#selected-location")).toHaveValue(JSON.stringify({ name: "Portland, ME, USA" }));
});

test("filling the location does not scroll the page to it", async ({ page }) => {
  await page.goto(fixture);
  await page.evaluate(() => document.querySelector("#application-form")!.insertAdjacentHTML("afterbegin", '<div style="height:3000px"></div>'));
  await page.getByRole("button", { name: "Fill fixture" }).evaluate((button: HTMLElement) => button.click());
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  expect(await page.evaluate(() => scrollY)).toBe(0);
});
