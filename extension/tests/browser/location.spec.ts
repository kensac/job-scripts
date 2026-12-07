import { test, expect } from "@playwright/test";

const fixture = "/tests/extension/location.html";
const saves = async (page: import("@playwright/test").Page) => JSON.parse(await page.locator("body").getAttribute("data-saves") || "[]");
const jerseyCity = { text: "Jersey City, New Jersey, United States", providerLocationId: "jersey_city_new_jersey_united_states" };

test("the location commits the first alternative's result and Ashby saves it once", async ({ page }) => {
  await page.goto(fixture);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(page.getByRole("combobox")).toHaveValue(jerseyCity.text);
  expect(await saves(page)).toEqual([jerseyCity]);
});

test("a slow geocoder is waited for, not abandoned for a coarser alternative", async ({ page }) => {
  // Ashby's geocoder answers after its 300 ms debounce plus the network.
  await page.goto(`${fixture}?geo-latency=3000`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 30000 });
  await expect(page.getByRole("combobox")).toHaveValue(jerseyCity.text);
  expect(await saves(page)).toEqual([jerseyCity]);
});

test("an alternative with no results moves on without saving an empty location", async ({ page }) => {
  await page.goto(`${fixture}?answer=${encodeURIComponent("Atlantis | Jersey City")}`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(page.getByRole("combobox")).toHaveValue(jerseyCity.text);
  expect(await saves(page)).toEqual([jerseyCity]);
});

test("refilling with a text Ashby already searched uses its cached results", async ({ page }) => {
  await page.goto(fixture);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  const searches = await page.locator("body").getAttribute("data-searches");
  await page.locator("#result").evaluate(output => { output.textContent = ""; });
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  // The second fill made no geocoder request: the query was served from cache.
  expect(await page.locator("body").getAttribute("data-searches")).toBe(searches);
  expect(await saves(page)).toEqual([jerseyCity, jerseyCity]);
});

test("a place the geocoder does not know leaves the field as it was", async ({ page }) => {
  await page.goto(`${fixture}?answer=Atlantis`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("false", { timeout: 20000 });
  await expect(page.getByRole("combobox")).toHaveValue("");
  expect(await saves(page)).toEqual([]);
});

test("the person's place is chosen whatever order the geocoder lists it in", async ({ page }) => {
  // Listed last, after "Jersey, Arkansas", "Jersey" and the state itself.
  await page.goto(`${fixture}?reverse=1`);
  await page.getByRole("button", { name: "Fill fixture" }).click();
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  await expect(page.getByRole("combobox")).toHaveValue(jerseyCity.text);
  expect(await saves(page)).toEqual([jerseyCity]);
});

test("filling the location does not scroll the page to it", async ({ page }) => {
  await page.goto(fixture);
  await page.evaluate(() => document.querySelector("form")!.insertAdjacentHTML("afterbegin", '<div style="height:3000px"></div>'));
  await page.getByRole("button", { name: "Fill fixture" }).evaluate((button: HTMLElement) => button.click());
  await expect(page.locator("#result")).toHaveText("true", { timeout: 20000 });
  expect(await page.evaluate(() => scrollY)).toBe(0);
});
