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

test("the person's state is chosen whatever order the geocoder lists its places in", async ({ page }) => {
  // The geocoder lists Jersey City, Wisconsin first; the person is in New Jersey.
  await page.goto(`${fixture}?reverse=1`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(value(page)).toHaveText("Jersey City, New Jersey, United States");
});

test("a city alone takes the profile's state among the places of that name", async ({ page }) => {
  await page.goto(`${fixture}?answer=Portland&profile=${encodeURIComponent("Portland,ME,US")}`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(value(page)).toHaveText("Portland, Maine, United States");
});
