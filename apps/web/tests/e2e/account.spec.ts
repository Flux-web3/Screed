import { expect, test } from "@playwright/test";

import { alert, expectAccessible, jobId, mock, PASSWORD, signIn, open } from "./helpers";

test.beforeEach(() => mock("reset"));

test("register, sign in, sign out", async ({ page, context }) => {
  await page.goto("/register");
  await page.locator("details.auth__alt > summary").click();
  await page.getByLabel("Email").fill("new@example.com");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill("something else entirely");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(alert(page)).toHaveText("The passwords do not match.");
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("status")).toContainText("check your inbox");
  await page.getByRole("link", { name: "Continue to sign in" }).click();
  await page.locator("details.auth__alt > summary").click();

  await page.getByLabel("Email").fill("new@example.com");
  await page.getByLabel("Password").fill("wrong password!");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(alert(page)).toContainText("Invalid email or password");

  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  // A new account has no Telegram yet: it links first, then continues to guided setup.
  await page.waitForURL("**/telegram?next=%2Fonboarding");
  await expect(page.getByRole("heading", { name: "Connect Telegram to continue" })).toBeVisible();
  // Product pages stay closed until Telegram is linked.
  await page.goto("/dashboard");
  await page.waitForURL("**/telegram?next=%2Fdashboard");
  await page.getByRole("button", { name: "Create linking link" }).click();
  await expect(page.getByRole("button", { name: /Open Telegram/ })).toBeVisible();
  // The bot confirms the link; the page notices by itself and moves on.
  await mock("link-telegram", { email: "new@example.com" });
  await page.waitForURL("**/dashboard", { timeout: 15_000 });

  const cookie = (await context.cookies()).find((c) => c.name === "screed_session");
  expect(cookie?.httpOnly).toBe(true);
  expect(cookie?.sameSite).toBe("Lax");
  expect(await page.evaluate(() => JSON.stringify(localStorage) + document.cookie)).not.toContain(
    "tok-",
  );

  await open(page, "Account");
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("link", { name: "Sign in", exact: true })).toBeVisible();
  expect((await context.cookies()).find((c) => c.name === "screed_session")).toBeUndefined();
});

test("the API sees the visitor address added by the trusted proxy, not one the browser chose", async ({
  page,
}) => {
  // Simulates the reverse proxy: the rightmost entry is the address it saw.
  await page.setExtraHTTPHeaders({ "x-forwarded-for": "203.0.113.9, 198.51.100.7" });
  await signIn(page);
  expect((await mock("last-forwarded-for")).value).toBe("198.51.100.7");
});

test("password reset and email verification link states", async ({ page }) => {
  await page.goto("/auth/reset-password");
  await page.getByLabel("Email").fill("ada@example.com");
  await page.getByRole("button", { name: /Send reset link/ }).click();
  await expect(page.getByRole("status")).toContainText("If an account exists");

  await page.goto("/auth/reset-password?token=bad-token");
  await page.getByLabel("New password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm new password").fill(PASSWORD);
  await page.getByRole("button", { name: /Set new password/ }).click();
  await expect(alert(page)).toContainText("invalid or has expired");

  await page.goto("/auth/reset-password?token=good-token");
  await page.getByLabel("New password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm new password").fill(PASSWORD);
  await page.getByRole("button", { name: /Set new password/ }).click();
  await expect(page.getByRole("status")).toContainText(/password (has been|was) (changed|reset)/i);

  // Verification needs a click, so link scanners that prefetch URLs cannot consume the token.
  await page.goto("/auth/verify-email?token=good-token");
  await page.getByRole("button", { name: "Verify my email" }).click();
  await expect(page.getByRole("status")).toHaveText("Your email address is verified.");
  await page.goto("/auth/verify-email?token=bad-token");
  await page.getByRole("button", { name: "Verify my email" }).click();
  await expect(alert(page)).toContainText("invalid or has expired");
});

test("mutations without the CSRF header or from another origin are refused", async ({
  page,
  request,
}) => {
  await signIn(page);
  const noHeader = await page.evaluate(() =>
    fetch("/api/proxy/me/saved-jobs/00000000-0000-4000-8000-000000000001", { method: "PUT" }).then(
      (r) => r.status,
    ),
  );
  expect(noHeader).toBe(403);
  const crossOrigin = await request.post("/api/auth/login", {
    headers: { origin: "https://evil.example", "x-screed-csrf": "1" },
    data: { email: "ada@example.com", password: PASSWORD },
  });
  expect(crossOrigin.status()).toBe(403);
  const admin = await page.evaluate(() => fetch("/api/proxy/admin/overview").then((r) => r.status));
  expect(admin).toBe(404);
});

test("preference profiles: create, edit, deactivate, delete, limit of five", async ({ page }) => {
  await signIn(page, "ada@example.com", "/preferences");
  await expect(page.getByText("0 of 5 profiles used.")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Backend roles");
  await page.getByLabel("Job titles").fill("Backend Engineer, Platform Engineer");
  await page.getByRole("checkbox", { name: "Remote" }).check();
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByRole("status")).toHaveText("Profile created.");
  const card = page.locator("li.card", { hasText: "Backend roles" });
  await expect(card.getByText("Default")).toBeVisible();
  await expect(card.getByText("Active", { exact: true })).toBeVisible();

  await card.getByRole("button", { name: "Edit Backend roles" }).click();
  await page.getByLabel("Profile name").fill("Backend and platform");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByRole("status")).toContainText("Profile updated");
  const renamed = page.locator("li.card", { hasText: "Backend and platform" });
  await renamed.getByRole("button", { name: "Deactivate Backend and platform" }).click();
  await expect(renamed.getByText("Inactive", { exact: true })).toBeVisible();
  await renamed.getByRole("button", { name: "Activate Backend and platform" }).click();
  await expect(renamed.getByText("Active", { exact: true })).toBeVisible();

  for (const name of ["Two", "Three", "Four", "Five"]) {
    await page.getByRole("button", { name: "New preference profile" }).click();
    await page.getByLabel("Profile name").fill(name);
    await page.getByRole("button", { name: "Save profile" }).click();
    await expect(page.getByRole("status")).toHaveText("Profile created.");
  }
  await expect(page.getByText("5 of 5 profiles used.")).toBeVisible();
  await expect(page.getByRole("button", { name: "New preference profile" })).toBeDisabled();

  await page
    .locator("li.card", { hasText: "Five" })
    .getByRole("button", { name: "Delete Five" })
    .click();
  const dialog = page.getByRole("dialog", { name: /Delete “Five”/ });
  await dialog.getByRole("button", { name: "Delete profile" }).click();
  await expect(page.getByRole("status")).toHaveText("Profile deleted.");
  await expect(page.getByText("4 of 5 profiles used.")).toBeVisible();
});

test("Career preferences: every profile, one press to its form, and room for five @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/profile/preferences");
  await page.getByRole("link", { name: "Set your target roles" }).click();
  await page.getByLabel("Profile name").fill("Backend");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByRole("status")).toHaveText("Profile created.");
  await expect(page).toHaveURL(/\/preferences$/);
  // The form does not come back on a reload.
  await page.reload();
  await expect(page.getByLabel("Profile name")).toHaveCount(0);

  for (const name of ["Data", "Design", "Writing", "Support"]) {
    await page.goto("/profile/preferences");
    await page.getByRole("link", { name: "Add another profile" }).click();
    await page.getByLabel("Profile name").fill(name);
    await page.getByRole("button", { name: "Save profile" }).click();
    await expect(page.getByRole("status")).toHaveText("Profile created.");
  }
  await page.goto("/profile/preferences");
  await expect(page.locator(".rows .item__title")).toHaveText([
    "Backend",
    "Data",
    "Design",
    "Writing",
    "Support",
  ]);
  await expect(page.getByRole("link", { name: "Add another profile" })).toHaveCount(0);
  await expectAccessible(page);

  await page.getByRole("link", { name: "Edit Data" }).click();
  await expect(page.getByLabel("Profile name")).toHaveValue("Data");
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page).toHaveURL(/\/preferences$/);
  await page.goto("/profile/preferences");
  const edit = page.getByRole("link", { name: "Edit preferences" });
  await expect(edit).toHaveClass(/button/);
  await edit.click();
  await expect(page.getByLabel("Profile name")).toHaveValue("Backend");
  // An address that asks for a sixth profile, or for one that is not there, opens no form.
  for (const query of ["new=1", "edit=00000000-0000-4000-d000-999999999999"]) {
    await page.goto(`/preferences?${query}`);
    await expect(page.getByText("5 of 5 profiles used.")).toBeVisible();
    await expect(page.getByLabel("Profile name")).toHaveCount(0);
  }
});

test("recommendations explain matches, filter and link to details", async ({ page }) => {
  await signIn(page);
  await expect(
    page.getByRole("heading", { name: "Tell SCREED what you are looking for" }),
  ).toBeVisible();
  await page
    .getByRole("link", { name: /preference profile/i })
    .first()
    .click();
  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Backend roles");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByRole("status")).toHaveText("Profile created.");

  await page.goto("/matches");
  const items = page.locator(".job-list > li");
  await expect(items).toHaveCount(3);
  await expect(items.first()).toContainText("90");
  await items.first().getByText("Why this match?").click();
  await expect(items.first()).toContainText(/title/i);
  await expectAccessible(page);

  await open(page, "Filters");
  await page.getByLabel("Minimum score").fill("80");
  await page.getByRole("button", { name: /Apply|Update|Filter/ }).click();
  await expect(page).toHaveURL(/min_score=80/);
  await expect(items).toHaveCount(1);

  await items.first().getByRole("link").first().click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Senior Backend Engineer");
  await expect(page.getByText(/Why it matches|Your match/i).first()).toBeVisible();
});

test("save and unsave jobs; saved list keeps closed jobs and filters", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Save job" }).click();
  await expect(page.getByRole("button", { name: "Saved ✓" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.goto(`/jobs/${jobId(3)}`);
  await page.getByRole("button", { name: "Save job" }).click();
  await expect(page.getByRole("button", { name: "Saved ✓" })).toBeVisible();

  await page.goto("/saved");
  await expect(page.locator(".job-list > li")).toHaveCount(2);
  await page.getByLabel("Status").selectOption("false");
  await page.getByRole("button", { name: "Show", exact: true }).click();
  await expect(page).toHaveURL(/offered=false/);
  await expect(page.locator(".job-list > li")).toHaveCount(1);
  await expect(page.locator(".job-list > li")).toContainText("Data Analyst");
  await page.getByLabel("Status").selectOption("");
  await page.getByLabel("Filter", { exact: true }).fill("backend");
  await page.getByRole("button", { name: "Show", exact: true }).click();
  await expect(page).toHaveURL(/q=backend/);
  await expect(page.locator(".job-list > li")).toHaveCount(1);
  await expectAccessible(page);

  await page.goto(`/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Saved ✓" }).click();
  await expect(page.getByRole("button", { name: "Save job" })).toBeVisible();
  await page.goto("/saved");
  await expect(page.locator(".job-list > li")).toHaveCount(1);
});

test("signed-out save sends you to sign in", async ({ page }) => {
  await page.goto(`/jobs/${jobId(1)}`);
  await page.getByRole("link", { name: /Sign in to save/ }).click();
  await expect(page).toHaveURL(/\/login\?next=(%2F|\/)jobs(%2F|\/)/);
});

test("alert settings require Telegram, then save, pause, resume and show history", async ({
  page,
}) => {
  // Unlinked: alert settings are behind the Telegram onboarding screen.
  await signIn(page, "ada@example.com", "/notifications", { linked: false });
  await expect(page.getByTestId("telegram-onboarding")).toBeVisible();
  await page.getByRole("button", { name: "Create linking link" }).click();
  await mock("link-telegram", { email: "ada@example.com" });
  await page.waitForURL("**/notifications", { timeout: 15_000 });
  await expect(page.getByLabel("Minimum match score")).toHaveValue("50");
  await page.getByLabel("Send me job alerts on Telegram").check();
  await expect(page.getByText("There is no daily limit.")).toBeVisible();
  await expect(page.getByLabel("At most per 24 hours")).toHaveCount(0);
  await page.getByLabel("How often").selectOption("daily");
  await expect(page.getByLabel(/Remind me on Telegram about application/)).toBeChecked();
  await page.getByLabel(/Remind me on Telegram about application/).uncheck();
  await page.getByLabel("Minimum match score").fill("70");
  await page.getByRole("button", { name: "Save alert settings" }).click();
  await expect(page.getByRole("status").first()).toContainText(/saved/i);
  await page.reload();
  await expect(page.getByLabel("Minimum match score")).toHaveValue("70");
  await expect(page.getByLabel("How often")).toHaveValue("daily");
  await expect(page.getByLabel(/Remind me on Telegram about application/)).not.toBeChecked();

  await page.getByRole("button", { name: "Pause for 1 week" }).click();
  await expect(page.getByText(/Alerts are paused until/)).toBeVisible();
  await page.getByRole("button", { name: "Resume alerts now" }).click();
  await expect(page.getByRole("button", { name: "Pause for 1 day" })).toBeVisible();

  await expect(page.getByText("Updated job").first()).toBeVisible();
  await expect(page.getByText(/Changed: salary/i).first()).toBeVisible();
  await expectAccessible(page);
});

test("telegram linking journey and unlink", async ({ page }) => {
  await signIn(page, "ada@example.com", "/telegram", { linked: false });
  await page.getByRole("button", { name: /Create (a )?link/i }).click();
  await expect(page.getByRole("button", { name: /Open Telegram/ })).toBeVisible();
  await mock("link-telegram", { email: "ada@example.com" });
  await page.waitForURL("**/dashboard", { timeout: 15_000 });
  await page.goto("/telegram");
  await expect(page.getByRole("heading", { name: "Linked" })).toBeVisible();
  await page
    .getByRole("button", { name: /Unlink/ })
    .first()
    .click();
  await page
    .getByRole("dialog", { name: "Unlink Telegram?" })
    .getByRole("button", { name: /Unlink/ })
    .click();
  await expect(page.getByRole("heading", { name: "Link your Telegram account" })).toBeVisible();
  // Unlinked again: product pages send the user back to onboarding.
  await page.goto("/saved");
  await page.waitForURL("**/telegram?next=%2Fsaved");
});

test("a browser whose session was ended elsewhere can sign in again", async ({ page }) => {
  await signIn(page, "ada@example.com", "/account");
  await mock("revoke-sessions"); // as deleting the account on another device does
  await page.goto("/account");
  await page.waitForURL("**/login?next=%2Faccount");
  await expect(page.getByRole("heading", { name: "Sign in to SCREED" })).toBeVisible();
  await signIn(page, "ada@example.com", "/account");
  // A live session still skips the form.
  await page.goto("/login?next=/account");
  await page.waitForURL("**/account");
});

test("account export and deletion with password confirmation", async ({ page }) => {
  await signIn(page, "ada@example.com", "/account");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export my data" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/\.json$/);

  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete your account?" });
  await dialog.getByLabel("Password").fill("not my password");
  await dialog.getByRole("button", { name: /Delete/ }).click();
  await expect(dialog.getByRole("alert")).toContainText("Password is incorrect");
  await dialog.getByLabel("Password").fill(PASSWORD);
  await dialog.getByRole("button", { name: /Delete/ }).click();
  await expect(page).toHaveURL(/\/$|\/\?deleted/);
  await expect(page.getByRole("link", { name: "Sign in", exact: true })).toBeVisible();
});

test("expired link: clear message, replacement link, then linking returns to the intended page", async ({
  page,
}) => {
  await mock("link-ttl", { ms: 3_000 });
  await signIn(page, "ada@example.com", "/searches", { linked: false });
  await page.getByRole("button", { name: "Create linking link" }).click();
  await expect(page.getByRole("button", { name: /Open Telegram/ })).toBeVisible();
  // The challenge expires before the bot confirms it.
  await expect(page.getByText(/linking link expired/)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("button", { name: /Open Telegram/ })).toHaveCount(0);
  await expect(page).toHaveURL(/\/telegram\?next=%2Fsearches/);
  // Request a replacement and complete linking with it.
  await mock("link-ttl", { ms: 10 * 60_000 });
  await page.getByRole("button", { name: "Create linking link" }).click();
  await expect(page.getByText(/linking link expired/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Open Telegram/ })).toBeVisible();
  await mock("link-telegram", { email: "ada@example.com" });
  await page.waitForURL("**/searches", { timeout: 15_000 });
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});

test("without bot configuration, unlinked users are held at an explained gate", async ({
  page,
}) => {
  await mock("telegram-configured", { configured: false });
  await signIn(page, "ada@example.com", "/dashboard", { linked: false });
  await expect(
    page.getByRole("heading", { name: "Telegram is temporarily unavailable" }),
  ).toBeVisible();
  await expect(page.getByTestId("telegram-unavailable")).toContainText("not configured");
  for (const path of ["/saved", "/searches", "/preferences", "/notifications"]) {
    await page.goto(path);
    await page.waitForURL(`**/telegram?next=${encodeURIComponent(path)}`);
  }
  // Account management stays available: export and sign out.
  await page.getByRole("link", { name: "manage your account" }).click();
  await page.waitForURL("**/account");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export my data" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.json$/);
  await expectAccessible(page);
  await open(page, "Account");
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("link", { name: "Sign in", exact: true })).toBeVisible();
});

test("without bot configuration, already-linked users keep full access", async ({ page }) => {
  await mock("telegram-configured", { configured: false });
  await signIn(page, "ada@example.com", "/dashboard");
  await expect(page).toHaveURL(/\/dashboard$/);
  await page.goto("/searches");
  await expect(page).toHaveURL(/\/searches$/);
});
