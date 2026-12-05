import { test, expect, type Page } from "@playwright/test";

const options = "/tests/extension/options-preview.html";
const calls = async (page: Page) => JSON.parse((await page.locator("body").getAttribute("data-calls")) || "[]") as Record<string, unknown>[];
const shoot = (name: string) => `test-results/screens/${name}.png`;
const TOKEN = "aaaaaaaaaaaaaaaaaaaaaaaa";

test("a setup page's request: confirm the host, grant it, pair, and close", async ({ page }) => {
  await page.goto(`${options}?pairing=id1&host=${encodeURIComponent("https://tracker.example/app")}`);
  await expect(page.getByRole("heading", { name: "Pair with tracker.example?" })).toBeVisible();
  await expect(page.getByText("https://tracker.example/app")).toBeVisible();
  await page.locator("#frame").screenshot({ path: shoot("options-confirm") });
  await page.getByRole("button", { name: "Pair", exact: true }).click();
  await expect(page.locator("body")).toHaveAttribute("data-closed", "true");
  const sent = await calls(page);
  expect(sent.filter((c) => "permission" in c || c.action === "confirm")).toEqual([
    { permission: "https://tracker.example/*" },
    { action: "confirm", id: "id1", headers: [] },
  ]);
});

test("headers an authenticating proxy needs go with the confirmation", async ({ page }) => {
  await page.goto(`${options}?pairing=id1&host=${encodeURIComponent("https://tracker.example")}`);
  await page.getByText("Headers this instance needs").click();
  await page.getByRole("button", { name: "Add a header" }).click();
  await page.getByLabel("Header 1 name").fill("CF-Access-Client-Id");
  await page.getByLabel("Header 1 value").fill("id.access");
  await page.getByRole("button", { name: "Pair", exact: true }).click();
  expect((await calls(page)).find((c) => c.action === "confirm")).toEqual({ action: "confirm", id: "id1", headers: [["CF-Access-Client-Id", "id.access"]] });
});

test("an http instance on the network warns it is unencrypted; a refused grant changes nothing", async ({ page }) => {
  await page.goto(`${options}?pairing=id1&host=${encodeURIComponent("http://192.168.1.20:8080")}&deny=1`);
  await expect(page.getByRole("note")).toContainText("not served over HTTPS");
  await page.getByRole("button", { name: "Pair", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Chrome did not allow the extension to reach 192.168.1.20");
  expect((await calls(page)).filter((c) => c.action === "confirm")).toEqual([]);
  await expect(page.locator("body")).not.toHaveAttribute("data-closed", "true");
});

test("Cancel declines the request so the setup page can revoke its token", async ({ page }) => {
  await page.goto(`${options}?pairing=id1&host=${encodeURIComponent("https://tracker.example")}`);
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-closed", "true");
  expect((await calls(page)).find((c) => c.action === "decline")).toEqual({ action: "decline", id: "id1" });
});

test("an expired request says so and offers nothing to confirm", async ({ page }) => {
  await page.goto(`${options}?pairing=gone`);
  await expect(page.getByRole("alert")).toContainText("This request has expired");
  await expect(page.getByRole("button", { name: "Pair", exact: true })).toHaveCount(0);
});

test("by hand: an address and a pasted token pair, after the address and token are checked", async ({ page }) => {
  await page.goto(options);
  await expect(page.getByRole("region", { name: "Connection" })).toContainText("Not connected");
  const form = page.getByRole("form", { name: "Pair by hand" });
  await form.getByLabel("Job Tracker address").fill("tracker.example");
  await form.getByRole("button", { name: "Pair" }).click();
  await expect(form.getByRole("alert")).toContainText("Enter the full address");
  await form.getByLabel("Job Tracker address").fill("https://tracker.example/app/");
  await form.getByRole("button", { name: "Pair" }).click();
  await expect(form.getByRole("alert")).toContainText("Paste the access token");
  await form.getByLabel("Access token").fill(TOKEN);
  await form.getByRole("button", { name: "Pair" }).click();
  await expect(page.getByRole("status")).toHaveText("Paired with tracker.example.");
  await expect(page.getByRole("region", { name: "Connection" })).toContainText("Paired with tracker.example");
  await expect(form.getByLabel("Access token")).toHaveValue("");
  expect((await calls(page)).filter((c) => "permission" in c || c.action === "connect")).toEqual([
    { permission: "https://tracker.example/*" },
    { action: "connect", url: "https://tracker.example/app", token: TOKEN, headers: {} },
  ]);
  await page.locator("#frame").screenshot({ path: shoot("options-paired") });
});

test("a token the instance refuses is said, and disconnecting says to revoke it there", async ({ page }) => {
  await page.goto(`${options}?refuse=1`);
  const form = page.getByRole("form", { name: "Pair by hand" });
  await form.getByLabel("Job Tracker address").fill("https://tracker.example");
  await form.getByLabel("Access token").fill(TOKEN);
  await form.getByRole("button", { name: "Pair" }).click();
  await expect(form.getByRole("alert")).toContainText("refused this access token");

  await page.goto(`${options}?current=${encodeURIComponent("https://tracker.example")}&paired=1`);
  await page.getByRole("button", { name: "Open its Set up the extension page" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-opened-tab", "https://tracker.example/extension");
  await page.getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByRole("status")).toContainText("Revoke the token");
  await expect(page.getByRole("region", { name: "Connection" })).toContainText("Not connected");
});

test("a preset build that never paired says it rides the site's session", async ({ page }) => {
  await page.goto(`${options}?current=${encodeURIComponent("https://tracker.example/app")}`);
  await expect(page.getByRole("region", { name: "Connection" })).toContainText("Using tracker.example");
  await expect(page.getByRole("region", { name: "Connection" })).toContainText("uses your session on that site");
  await expect(page.getByRole("button", { name: "Disconnect" })).toHaveCount(0);
});
