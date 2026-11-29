import { test, expect, type Page } from "@playwright/test";

const fixture = "/tests/extension/account-preview.html";
const body = (page: Page) => page.locator("body");
const calls = async (page: Page) => JSON.parse((await body(page).getAttribute("data-calls")) || "[]") as { path: string; method: string; body: unknown }[];
const panelText = (page: Page) => page.locator("#jt-apply").innerText();

test("Workday: one press creates the account, types the emailed code, and says it was created", async ({ page }) => {
  await page.goto(fixture + "?site=workday");
  const go = page.getByRole("button", { name: "Create account for Acme Example" });
  await expect(go).toBeVisible();
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/account-signup-light.png" });
  await go.click();
  await expect(body(page)).toHaveAttribute("data-step", "done");
  await expect(body(page)).toHaveAttribute("data-typed-email", "acme-apply@example.org");
  await expect(body(page)).toHaveAttribute("data-passwords-match", "true");
  await expect(body(page)).toHaveAttribute("data-consent", "true");
  await expect(body(page)).toHaveAttribute("data-typed-code", "right");
  await expect(page.getByLabel("Account status")).toHaveText("Account created for Acme Example as acme-apply@example.org. Saved in Job Tracker.");
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/account-created-light.png" });
  await expect.poll(async () => (await calls(page)).map((c) => `${c.method} ${c.path}`)).toEqual(expect.arrayContaining([
    "POST user/apply/accounts", "GET user/apply/accounts/5/verification", "POST user/apply/accounts/5/signed-up",
  ]));
  const made = await calls(page);
  expect(made.find((c) => c.path === "user/apply/accounts")!.body).toMatchObject({ ats: "site", company: "Acme Example" });
});

test("the password and the code never appear in the panel", async ({ page }) => {
  await page.goto(fixture + "?site=workday&mail=slow");
  await page.getByRole("button", { name: "Create account for Acme Example" }).click();
  await expect(page.getByLabel("Account status")).toContainText("Verification email sent to acme-apply@example.org; waiting for it to arrive.");
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/account-waiting-light.png" });
  expect(await panelText(page)).not.toContain("Fixture!Passw0rd#2026");
  await expect(body(page)).toHaveAttribute("data-step", "done", { timeout: 15000 });
  expect(await panelText(page)).not.toContain("482913");
  expect(await page.locator("#wd-pw, input[type=password]").count()).toBe(0);
});

test("a refused sign-up says what the site said", async ({ page }) => {
  await page.goto(fixture + "?site=workday&reject=1&theme=dark");
  await page.getByRole("button", { name: "Create account for Acme Example" }).click();
  await expect(page.getByLabel("Account status")).toContainText('the site said "An account with this email address already exists"', { timeout: 20000 });
  await expect(page.getByRole("button", { name: "Create account for Acme Example" })).toBeEnabled();
  await page.locator("#jt-apply").screenshot({ path: "test-results/screens/account-failed-dark.png" });
  expect((await calls(page)).some((c) => c.path.endsWith("/signed-up"))).toBe(false);
});

test("iCIMS: Sign in types the saved account and records the sign-in", async ({ page }) => {
  await page.goto(fixture + "?site=icims");
  await page.getByRole("button", { name: "Sign in to Acme Example" }).click();
  await expect(body(page)).toHaveAttribute("data-step", "done");
  await expect(body(page)).toHaveAttribute("data-typed-email", "acme-apply@example.org");
  await expect(body(page)).toHaveAttribute("data-passwords-match", "true");
  await expect.poll(async () => (await calls(page)).map((c) => c.path)).toContain("user/apply/accounts/5/signed-in");
  await expect(page.getByLabel("Account status")).toHaveText("Signed in to Acme Example as acme-apply@example.org.");
});

test("iCIMS without a saved account says so and types nothing", async ({ page }) => {
  await page.goto(fixture + "?site=icims&account=none");
  await page.getByRole("button", { name: "Sign in to Acme Example" }).click();
  await expect(page.getByLabel("Account status")).toContainText("Job Tracker has no account for this site");
  await expect(page.locator("#ic-email")).toHaveValue("");
});

test("Oracle: the address, then the emailed PIN, with no password", async ({ page }) => {
  await page.goto(fixture + "?site=oracle");
  await page.getByRole("button", { name: "Continue as your Job Tracker address" }).click();
  await expect(body(page)).toHaveAttribute("data-step", "done");
  await expect(body(page)).toHaveAttribute("data-typed-email", "acme-apply@example.org");
  await expect(body(page)).toHaveAttribute("data-typed-code", "right");
  await expect.poll(async () => (await calls(page)).map((c) => c.path)).toContain("user/apply/accounts/5/signed-in");
});

test("an unreadable mailbox keeps waiting and says the email was sent", async ({ page }) => {
  await page.goto(fixture + "?site=oracle&mail=off");
  await page.getByRole("button", { name: "Continue as your Job Tracker address" }).click();
  await expect(page.getByLabel("Account status")).toContainText("Verification email sent to acme-apply@example.org; waiting for it to arrive.");
  await expect(page.getByRole("button", { name: "Waiting for the email…" })).toBeDisabled();
  await expect(body(page)).toHaveAttribute("data-step", "code");
});
