import { test, expect, type Page } from "@playwright/test";

const popup = "/tests/extension/popup-preview.html";
const calls = async (page: Page) => JSON.parse((await page.locator("body").getAttribute("data-calls")) || "[]") as Record<string, unknown>[];
const queue = (page: Page) => page.getByRole("region", { name: "Apply queue" });
const shoot = (name: string) => `test-results/screens/${name}.png`;

test("lists the queue newest first with pay, places and how long each has been up", async ({ page }) => {
  await page.goto(popup);
  const list = queue(page).getByRole("list", { name: "Postings to apply to" });
  await expect(list.getByRole("listitem")).toHaveCount(7);
  await expect(queue(page).getByLabel("8 postings")).toBeVisible();
  const first = list.getByRole("listitem").first();
  await expect(first.getByRole("link")).toContainText("Software Engineer, Platform");
  await expect(first).toContainText("Example Labs · Greenhouse · New York, NY · Remote (US)");
  await expect(first).toContainText("$140K–$175K a year");
  await expect(list.getByRole("listitem").nth(1)).toContainText("$60–$75 an hour");
  await expect(list.getByRole("listitem").nth(3)).toContainText("Competitive salary and equity");
  await expect(list.getByRole("listitem").nth(2)).toContainText("Jersey City, NJ · Hoboken, NJ +1");
  await expect(list.getByRole("listitem").nth(4)).toContainText("Found ");
  await page.locator("#frame").screenshot({ path: shoot("popup-light") });
});

test("Show more reads the next step after the cursor", async ({ page }) => {
  await page.goto(popup);
  await queue(page).getByRole("button", { name: "Show more" }).click();
  await expect(queue(page).getByRole("listitem")).toHaveCount(8);
  await expect(queue(page).getByRole("button", { name: "Show more" })).toHaveCount(0);
  expect((await calls(page)).filter((c) => c.action === "page").map((c) => c.after ?? null)).toEqual([null, "7"]);
});

test("Open the next job opens it in this tab and closes the popup", async ({ page }) => {
  await page.goto(popup + "?opened=31");
  await expect(queue(page).getByRole("listitem").first().getByText("Opened")).toBeVisible();
  await queue(page).getByRole("button", { name: /Open the next job/ }).click();
  await expect(page.locator("body")).toHaveAttribute("data-opened", "https://jobs.example.com/ashby/30");
  await expect(page.locator("body")).toHaveAttribute("data-closed", "true");
  const next = (await calls(page)).find((c) => c.action === "next");
  expect(next).toMatchObject({ tabId: 7, tabUrl: "https://jobs.example.com/greenhouse/31/application" });
});

test("a row opens in this tab, or in a background tab with a modifier", async ({ page }) => {
  await page.goto(popup);
  const row = queue(page).getByRole("listitem").nth(2).getByRole("link");
  await row.click({ modifiers: ["ControlOrMeta"] });
  await expect(page.locator("body")).toHaveAttribute("data-opened", "https://jobs.example.com/lever/29");
  await expect(page.locator("body")).not.toHaveAttribute("data-closed", "true");
  expect((await calls(page)).find((c) => c.action === "open")).toMatchObject({ newTab: true });
  await expect(queue(page).getByRole("listitem").nth(2).getByText("Opened")).toBeVisible();
});

test("Hide removes a posting from the board and the count", async ({ page }) => {
  await page.goto(popup);
  await queue(page).getByRole("button", { name: "Hide Backend Engineer from your board" }).click();
  await expect(queue(page).getByRole("link", { name: /Backend Engineer/ })).toHaveCount(0);
  await expect(queue(page).getByLabel("7 postings")).toBeVisible();
  await expect(queue(page).getByRole("status")).toHaveText("Hidden from your board: Backend Engineer.");
});

test("a failed hide says so and keeps the row", async ({ page }) => {
  await page.goto(popup + "?hide-error=1");
  await queue(page).getByRole("button", { name: "Hide Backend Engineer from your board" }).click();
  await expect(queue(page).getByRole("status")).toContainText("Could not hide Backend Engineer");
  await expect(queue(page).getByRole("link", { name: /Backend Engineer/ })).toHaveCount(1);
});

test("an ended session asks for sign-in instead of showing an empty queue", async ({ page }) => {
  await page.goto(popup + "?queue=signin");
  await expect(queue(page).getByRole("alert")).toContainText("Your Job Tracker session has ended");
  await queue(page).getByRole("button", { name: "Sign in to Job Tracker" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-opened-tab", "https://tracker.example");
});

test("a failed read is an error with a retry, never an empty queue", async ({ page }) => {
  await page.goto(popup + "?queue=error");
  await expect(queue(page).getByRole("alert")).toContainText("Could not read your apply queue (503)");
  await expect(queue(page).getByText(/Nothing to apply to/)).toHaveCount(0);
  await expect(queue(page).getByRole("button", { name: "Try again" })).toBeVisible();
});

test("loading and empty are their own states", async ({ page }) => {
  await page.goto(popup + "?queue=loading");
  await expect(queue(page).getByRole("status")).toHaveText("Reading your apply queue…");
  await page.goto(popup + "?queue=empty");
  await expect(queue(page)).toContainText("Nothing to apply to right now");
  await expect(queue(page).getByRole("button", { name: /Open the next job/ })).toHaveCount(0);
});

test("every job opened this session offers to start over", async ({ page }) => {
  await page.goto(popup + "?opened=31,30,29,28,27,26,25,24");
  await queue(page).getByRole("button", { name: "Show more" }).click();
  await expect(queue(page).getByRole("button", { name: /Every job opened this session/ })).toBeVisible();
  await queue(page).getByRole("button", { name: "Start the queue over" }).click();
  await expect(queue(page).getByText("Opened")).toHaveCount(0);
});

test("on a form the popup autofills the page and shows the shortcut", async ({ page }) => {
  await page.goto(popup + "?tab=form");
  const here = page.getByRole("region", { name: "This page" });
  await expect(here).toContainText("Software Engineer, Platform · Example Labs");
  await expect(here).toContainText("jobs.example.com · On your board");
  await expect(here.getByRole("button", { name: /Autofill this page/ })).toContainText("Alt+Shift+F");
  await here.getByRole("button", { name: /Autofill this page/ }).click();
  await expect(page.locator("body")).toHaveAttribute("data-closed", "true");
  expect((await calls(page)).find((c) => c.kind === "tab" && c.action === "autofill")).toMatchObject({ tabId: 7 });
});

test("each tab state says what it is", async ({ page }) => {
  const here = page.getByRole("region", { name: "This page" });
  await page.goto(popup + "?tab=none");
  await expect(here).toContainText("No application open");
  await page.goto(popup + "?tab=absent");
  await expect(here).toContainText("Not a form Job Tracker fills");
  await page.goto(popup + "?tab=posting");
  await expect(here).toContainText("Open the application form and the panel appears");
  await page.goto(popup + "?tab=busy");
  await expect(here).toContainText("Autofill is running on this page");
  await expect(here).toContainText("Not on your board");
  await page.goto(popup + "?tab=filled");
  await expect(here.getByRole("button", { name: /Fill remaining blanks/ })).toBeVisible();
  await page.goto(popup + "?tab=recorded");
  await expect(here).toContainText("Submitted and saved to your board");
});

test("dark theme follows the saved panel theme", async ({ page }) => {
  await page.goto(popup + "?theme=dark");
  await expect(page.locator("#jt-apply")).toHaveAttribute("data-jt-theme", "dark");
  await expect(queue(page).getByRole("listitem")).toHaveCount(7);
  const ink = await page.locator("#jt-apply").evaluate((n) => getComputedStyle(n).backgroundColor);
  expect(ink).toBe("rgb(32, 30, 26)");
  await page.locator("#frame").screenshot({ path: shoot("popup-dark") });
});

test("before connecting, the popup offers to connect instead of reading anything", async ({ page }) => {
  await page.goto(popup + "?instance=none");
  await expect(page.getByRole("region", { name: "Connect" })).toContainText("Connect to your Job Tracker");
  await expect(queue(page)).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Open board" })).toHaveCount(0);
  await page.getByRole("button", { name: "Connect to Job Tracker" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-opened-options", "true");
  expect((await calls(page)).filter((c) => c.kind !== "instance")).toEqual([]);
});

test("a connected popup names its instance and links its board there", async ({ page }) => {
  await page.goto(popup);
  await expect(page.getByText("Connected to tracker.example")).toBeVisible();
  await page.getByRole("link", { name: "Open board" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-opened-tab", "https://tracker.example/app");
  await page.getByRole("button", { name: "Change" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-opened-options", "true");
});

test("a refused token says to reconnect and links the setup page, never an empty queue", async ({ page }) => {
  await page.goto(popup + "?queue=reconnect");
  await expect(queue(page).getByRole("alert")).toContainText("no longer accepts this extension's access token");
  await queue(page).getByRole("button", { name: "Reconnect" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-opened-tab", "https://tracker.example/app/extension");
});
