import { test, expect } from "@playwright/test";

test("existing submission is visible before filling", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1&applied=1");
  const notice = page.getByRole("status", { name: "Existing application" });
  await expect(notice).toContainText("You already submitted this application.");
  await expect(notice).toContainText("Application Submitted · 2026-09-01");
  await expect(page.locator("#name")).toHaveValue("");
});

test("completed autofill saves to the board without submitting", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1");
  await page.locator("#jt-autofill").click();
  await expect(page.getByText("Saved to your board. Existing status and application date preserved.", { exact: true })).toBeVisible();
  await expect(page.locator("body")).toHaveAttribute("data-track-requests", "1");
  await expect(page.locator("#name")).toHaveValue("Alex Morgan");
  await expect(page.locator("#demo-submit")).toBeVisible();
});

test("a failed board save keeps the form and offers retry", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1&track-error=1");
  await page.locator("#jt-autofill").click();
  await expect(page.getByRole("button", { name: "Retry saving to board" })).toBeVisible();
  await expect(page.locator("#name")).toHaveValue("Alex Morgan");
  await page.getByRole("button", { name: "Retry saving to board" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-track-requests", "2");
});

// Greenhouse drops a required react-select's hidden input once the person
// answers it. That changed the page signature, the fill was dropped, and
// Submit recorded a new fill with no fields beside the real one.
test("a control appearing beside the filled ones keeps the fill for Submit", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1");
  await page.locator("#jt-autofill").click();
  await expect(page.getByText("Saved to your board. Existing status and application date preserved.", { exact: true })).toBeVisible();
  await page.evaluate(() => document.getElementById("demo-form")!.insertAdjacentHTML("afterbegin", '<input tabindex="-1" aria-hidden="true">'));
  // The page watcher ticks every 700ms.
  await page.waitForTimeout(1500);
  await expect(page.getByText("The form moved to a new page.")).toHaveCount(0);
  await page.locator("#demo-submit").click();
  await expect(page).toHaveURL(/state=confirmed/);
  await expect(page.getByRole("button", { name: "Retry saving" })).toBeVisible();
  // The attempt carried the fill's id, so recording it opened no new fill.
  await expect(page.locator("body")).not.toHaveAttribute("data-resolve-requests", /./);
});

test("a recorded submission offers the next job in the queue", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1");
  await page.locator("#jt-autofill").click();
  await expect(page.getByText("Saved to your board. Existing status and application date preserved.", { exact: true })).toBeVisible();
  await page.locator("#demo-submit").click();
  await expect(page.getByRole("button", { name: "Retry saving" })).toBeVisible();
  await page.goto("/tests/extension/panel-preview.html?state=confirmed&next=empty");
  await expect(page.getByRole("heading", { name: "Saved to your board" })).toBeVisible();
  const next = page.getByRole("button", { name: /Open the next job in your queue/ });
  await next.click();
  await expect(page.locator("body")).toHaveAttribute("data-queue-action", "next");
  await expect(page.getByText("Your queue is empty: every open posting on your board that Job Tracker can fill has an application.")).toBeVisible();
  await expect(next).toBeEnabled();
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/panel-next-job.png" });
});

test("a new page under the same url offers Autofill again", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1");
  await page.locator("#jt-autofill").click();
  await expect(page.getByText("Saved to your board. Existing status and application date preserved.", { exact: true })).toBeVisible();
  await page.evaluate(() => {
    for (const label of document.querySelectorAll("#demo-form label")) label.remove();
    document.getElementById("demo-form")!.insertAdjacentHTML("afterbegin", '<label>Phone<input id="phone"></label>');
  });
  await expect(page.getByText("The form moved to a new page.")).toBeVisible();
});

// Breezy HR holds every section of its form on one page and shows the next
// on Continue: the same controls, the filled ones hidden and new ones shown.
test("a section shown in place of the filled one offers Autofill again", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1");
  await page.evaluate(() => document.getElementById("demo-form")!.insertAdjacentHTML("beforeend", '<section id="next" style="display:none"><label>Phone<input id="phone"></label></section>'));
  await page.locator("#jt-autofill").click();
  await expect(page.getByText("Saved to your board. Existing status and application date preserved.", { exact: true })).toBeVisible();
  await page.evaluate(() => {
    for (const label of document.querySelectorAll("#demo-form > label")) (label as HTMLElement).style.display = "none";
    document.getElementById("next")!.style.display = "";
  });
  await expect(page.getByText("The form moved to a new page.")).toBeVisible();
});

// Breezy HR reads the resume the fill uploads and opens an editor per role it
// found before the fill reaches the entries: those are the page's, not the
// person's, so the first fill still fills them.
test("entries the page added before the first fill are filled, not kept", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1&group=1");
  await page.locator("#jt-autofill").click();
  await expect(page.getByText("Saved to your board. Existing status and application date preserved.", { exact: true })).toBeVisible();
  await expect(page.locator("#experience")).toHaveValue("2 entries");
});

// A place search shows one place of the answer's alternatives. Compared
// with the whole answer, that read as the person's own typing, and the
// bank learned the fill's pick under the label for every later form.
test("the place a fill chose is not remembered as the person's answer", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1&place=1");
  await page.locator("#jt-autofill").click();
  await expect(page.getByText("Saved to your board. Existing status and application date preserved.", { exact: true })).toBeVisible();
  await expect(page.locator("#place")).toHaveValue("Jersey City, New Jersey, United States");
  await page.locator("#demo-submit").click();
  await expect(page).toHaveURL(/state=confirmed/);
  await expect(page.locator("body")).toHaveAttribute("data-submitted", /./);
  const { fields } = JSON.parse((await page.locator("body").getAttribute("data-submitted"))!);
  expect(fields.find((f: { key: string }) => f.key === "place")).toEqual({ key: "place", final: "Jersey City, New Jersey, United States", remember: false });
});

test("a place the person changed after the fill is remembered", async ({ page }) => {
  await page.goto("/tests/extension/panel-preview.html?reset=1&place=1");
  await page.locator("#jt-autofill").click();
  await expect(page.getByText("Saved to your board. Existing status and application date preserved.", { exact: true })).toBeVisible();
  await page.locator("#place").fill("Hoboken, New Jersey, United States");
  await page.locator("#demo-submit").click();
  await expect(page).toHaveURL(/state=confirmed/);
  await expect(page.locator("body")).toHaveAttribute("data-submitted", /./);
  const { fields } = JSON.parse((await page.locator("body").getAttribute("data-submitted"))!);
  expect(fields.find((f: { key: string }) => f.key === "place")).toMatchObject({ final: "Hoboken, New Jersey, United States", remember: true });
});
