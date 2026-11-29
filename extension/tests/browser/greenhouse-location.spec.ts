import { test, expect } from "@playwright/test";

const fixture = "/tests/extension/greenhouse-location.html";
const value = (page: import("@playwright/test").Page) => page.locator(".select__single-value");

test("Greenhouse's location takes the place its search found for the profile's city", async ({ page }) => {
  await page.goto(fixture);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(value(page)).toHaveText("Jersey City, New Jersey, United States");
  await expect(page.locator("#current")).toHaveText("Jersey City, New Jersey, United States");
});

test("a remembered place name is chosen as found", async ({ page }) => {
  await page.goto(`${fixture}?answer=${encodeURIComponent("Jersey City, New Jersey, United States")}`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(value(page)).toHaveText("Jersey City, New Jersey, United States");
});

test("a slow geocoder is waited for", async ({ page }) => {
  await page.goto(`${fixture}?latency=2500`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 30000 });
  await expect(value(page)).toHaveText("Jersey City, New Jersey, United States");
});

test("a place the geocoder does not know is reported unfilled", async ({ page }) => {
  await page.goto(`${fixture}?answer=Atlantis`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("false", { timeout: 20000 });
  await expect(value(page)).toHaveCount(0);
});
