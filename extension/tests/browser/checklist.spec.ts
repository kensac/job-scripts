import { test, expect, type Page } from "@playwright/test";

const preview = "/tests/extension/panel-preview.html?reset=1";
async function filled(page: Page, extra = "") {
  await page.goto(preview + extra);
  await page.locator("#jt-autofill").click();
  const list = page.getByRole("region", { name: "Fields needing attention" });
  await expect(list).toBeVisible();
  return list;
}

test("the checklist groups what is left by what the person has to do", async ({ page }) => {
  const list = await filled(page, "&required=portfolio");
  await expect(list.getByRole("heading", { name: "Before you submit" })).toBeVisible();
  await expect(list.getByRole("group", { name: "Required and blank" }).getByRole("button", { name: "Portfolio URL Required" })).toBeVisible();
  await expect(list.getByRole("group", { name: "Files to attach" }).getByRole("button", { name: "Resume / CV Attach file" })).toBeVisible();
  await expect(list.getByRole("group", { name: "Optional and blank" })).toHaveCount(0);
  await expect(list).toContainText("4 of 6 answered · 2 still needed");
  await expect(list.getByRole("progressbar", { name: "Fields answered" })).toHaveAttribute("value", "4");
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/checklist-light.png" });
});

test("a model answer waits in the checklist until the person reads it", async ({ page }) => {
  const list = await filled(page, "&ai=1&theme=dark");
  await expect(page.locator("#portfolio")).toHaveValue("https://alex.example.com");
  const generated = list.getByRole("group", { name: "AI answers to check" });
  await expect(generated.getByRole("button", { name: "Portfolio URL Check answer" })).toBeVisible();
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/checklist-dark.png" });
  await generated.getByRole("button", { name: "Portfolio URL Check answer" }).click();
  await expect(page.locator("#portfolio")).toBeFocused();
  await list.getByRole("button", { name: "Portfolio URL looks right" }).click();
  await expect(list.getByRole("group", { name: "AI answers to check" })).toHaveCount(0);
  await expect(page.locator("#portfolio")).toHaveValue("https://alex.example.com");
  // Saved with the fill at the revision read, not held in the panel.
  await expect(page.locator("body")).toHaveAttribute("data-approved", JSON.stringify({ key: "portfolio", revision: 0 }));
});

test("an approval the API did not save leaves the answer to check", async ({ page }) => {
  const list = await filled(page, "&ai=1&approve-error=1");
  await list.getByRole("button", { name: "Portfolio URL looks right" }).click();
  await expect(page.getByText("Could not save that approval. The answer stays on the list to check.")).toBeVisible();
  await expect(list.getByRole("group", { name: "AI answers to check" }).getByRole("button", { name: "Portfolio URL Check answer" })).toBeVisible();
});

test("an answer the person typed over is no longer the model's to check", async ({ page }) => {
  const list = await filled(page, "&ai=1");
  await page.locator("#portfolio").fill("https://mine.example.com");
  await expect(list.getByRole("group", { name: "AI answers to check" })).toHaveCount(0);
});

test("a select still on its placeholder is blank, whatever its text says", async ({ page }) => {
  const list = await filled(page, "&select=1&required=authorization");
  const required = list.getByRole("group", { name: "Required and blank" });
  await expect(required.getByRole("button", { name: "Work authorization Required" })).toBeVisible();
  // Keys, not selectOption: a script-set value raises no trusted event, and
  // the panel follows the person's own edits.
  await page.locator("#authorization").focus();
  await page.keyboard.press("ArrowDown");
  await expect(page.locator("#authorization")).toHaveValue("yes");
  await expect(list.getByRole("group", { name: "Required and blank" })).toHaveCount(0);
});

test("progress follows the form as the person fills it", async ({ page }) => {
  const list = await filled(page, "&required=portfolio");
  await page.locator("#portfolio").fill("https://example.com/portfolio");
  await expect(list).toContainText("5 of 6 answered · 1 still needed");
  await expect(list.getByRole("group", { name: "Required and blank" })).toHaveCount(0);
  await expect(list.getByRole("group", { name: "Files to attach" })).toBeVisible();
});
