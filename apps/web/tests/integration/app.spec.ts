import { createHmac } from "node:crypto";
/**
 * Real web ⇄ API ⇄ PostgreSQL integration tests (see playwright.integration.config.ts).
 *
 * Every request goes through the production Next.js build, its BFF routes and
 * the real FastAPI application backed by a disposable database. Jobs are the
 * synthetic fixture datasets (labelled as such); accounts are throwaway
 * addresses on the reserved example.com domain.
 */
import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";

import { expect, test, type Page } from "@playwright/test";

import { API_PORT, INTEGRATION_API_ENV, TELEGRAM_PORT } from "../../playwright.integration.config";

const API = `http://127.0.0.1:${API_PORT}`;
const PASSWORD = "integration horse battery staple";
const PYTHON = process.env.SCREED_PYTHON ?? "python";
const RUN = Date.now().toString(36);
let counter = 0;
const newEmail = (label: string) => `${label}-${RUN}-${++counter}@example.com`;

/** Run a Python entry point against the same disposable database as the API. */
function python(args: string[]): string {
  return execFileSync(PYTHON, args, {
    cwd: "../api",
    env: { ...process.env, ...INTEGRATION_API_ENV },
    encoding: "utf8",
    timeout: 120_000,
  });
}

const statusText = (page: Page) =>
  page.locator("#main").getByRole("status").filter({ hasText: /\S/ });
const alertText = (page: Page) =>
  page.locator("#main").getByRole("alert").filter({ hasText: /\S/ });

async function register(page: Page, email: string) {
  await page.goto("/register");
  await page.locator("details.auth__alt > summary").click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(statusText(page)).toContainText("account is ready");
}

async function signIn(page: Page, email: string, next = "/dashboard") {
  await page.goto(`/login?next=${encodeURIComponent(next)}`);
  await page.locator("details.auth__alt > summary").click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(`**${next}`);
}

let chatIds = 0;

/** A Telegram update as the real bot webhook receives it. */
function telegramUpdate(chatId: number, text: string) {
  return {
    update_id: chatId * 10 + ++chatIds,
    message: {
      message_id: 1,
      date: 0,
      from: { id: chatId, is_bot: false, first_name: "Integration" },
      chat: { id: chatId, type: "private" },
      text,
    },
  };
}

/** Link exactly as production does: a one-time challenge, confirmed by the bot webhook. */
async function linkTelegram(page: Page): Promise<number> {
  const link = await proxy(page, "me/telegram/link", { method: "POST" });
  expect(link.status).toBe(201);
  const chatId = 700_000 + Math.floor(Math.random() * 100_000) + ++chatIds;
  const accepted = await page.request.post(`${API}/v1/telegram/webhook`, {
    headers: { "X-Telegram-Bot-Api-Secret-Token": INTEGRATION_API_ENV.TELEGRAM_WEBHOOK_SECRET },
    data: telegramUpdate(chatId, `/start ${link.body.code}`),
  });
  expect(accepted.status()).toBe(200);
  expect((await proxy(page, "me/telegram")).body.linked).toBe(true);
  return chatId;
}

/**
 * Register and sign in. Product pages require a linked Telegram account, so the
 * account is linked through the real webhook unless `linked: false`.
 */
async function newAccount(
  page: Page,
  label: string,
  next = "/dashboard",
  { linked = true }: { linked?: boolean } = {},
) {
  const email = newEmail(label);
  await register(page, email);
  await signIn(page, email, "/account");
  if (linked) await linkTelegram(page);
  if (next !== "/account") await page.goto(next);
  return email;
}

/** Same-origin call through the BFF proxy, as the browser code makes it. */
function proxy(page: Page, path: string, init: { method?: string; body?: unknown } = {}) {
  return page.evaluate(
    async ({ path, init }) => {
      const response = await fetch(`/api/proxy/${path}`, {
        method: init.method ?? "GET",
        headers: { "Content-Type": "application/json", "x-screed-csrf": "1" },
        body: init.body === undefined ? undefined : JSON.stringify(init.body),
      });
      const text = await response.text();
      return { status: response.status, body: text ? JSON.parse(text) : null };
    },
    { path, init },
  );
}

test("the API is ready on a migrated database and reports email as unavailable", async ({
  request,
}) => {
  const ready = await request.get(`${API}/health/ready`);
  expect(ready.status()).toBe(200);
  const body = await ready.json();
  expect(body.checks.database).toBe("ok");
  expect(body.checks.migrations).toBe("ok");
  expect(ready.headers()["x-request-id"]).toMatch(/^[a-f0-9]{32}$/);
  const capabilities = await (await request.get(`${API}/v1/capabilities`)).json();
  expect(capabilities.email_delivery).toBe("unavailable");
});

test("registration, sign in, sign out and wrong-password handling", async ({ page, context }) => {
  const email = newEmail("account");
  await register(page, email);
  // The honest message: no email provider is configured in this environment.
  await expect(statusText(page)).toContainText("no email was sent");

  await page.goto("/login");
  await page.locator("details.auth__alt > summary").click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("not the right password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(alertText(page)).toContainText("Invalid email or password");

  // A new account has no Telegram: signing in lands on the onboarding screen.
  await page.goto("/login?next=%2Fdashboard");
  await page.locator("details.auth__alt > summary").click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/telegram?next=%2Fdashboard");
  await expect(page.getByTestId("telegram-onboarding")).toBeVisible();
  const cookie = (await context.cookies()).find((c) => c.name === "screed_session");
  expect(cookie?.httpOnly).toBe(true);
  expect((await proxy(page, "me")).body.email).toBe(email);
  // Create the challenge in the page, confirm it through the real bot webhook,
  // and the page moves on to the dashboard by itself.
  const created = page.waitForResponse(
    (r) => r.url().endsWith("/api/proxy/me/telegram/link") && r.status() === 201,
  );
  await page.getByRole("button", { name: "Create linking link" }).click();
  const { code } = (await (await created).json()) as { code: string };
  const accepted = await page.request.post(`${API}/v1/telegram/webhook`, {
    headers: { "X-Telegram-Bot-Api-Secret-Token": INTEGRATION_API_ENV.TELEGRAM_WEBHOOK_SECRET },
    data: telegramUpdate(650_000 + Math.floor(Math.random() * 40_000), `/start ${code}`),
  });
  expect(accepted.status()).toBe(200);
  await page.waitForURL("**/dashboard", { timeout: 20_000 });

  await page.locator("details.pop > summary", { hasText: "Account" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("link", { name: "Sign in", exact: true })).toBeVisible();
  expect((await context.cookies()).find((c) => c.name === "screed_session")).toBeUndefined();
  expect((await proxy(page, "me")).status).toBe(401);
});

test("search lists real API results, filters, paginates and opens details", async ({ page }) => {
  await page.goto("/jobs");
  await expect(page.getByText("Showing 20 jobs.")).toBeVisible();
  await page
    .getByRole("navigation", { name: "Pagination" })
    .getByRole("link", { name: /Next/ })
    .click();
  await expect(page).toHaveURL(/cursor=/);
  await expect(page.locator(".job-list > li").first()).toBeVisible();

  await page.goto("/jobs");
  await page.getByLabel("Keywords").fill("platform engineer");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page).toHaveURL(/q=platform/);
  // Results stream in after the page itself.
  await expect(page.getByRole("list", { name: "Active filters" })).toContainText("platform");
  await expect(page.locator(".job-list > li").first()).toBeVisible();
  const titles = await page.locator(".job-list > li h3, .job-list > li h2").allInnerTexts();
  expect(titles.length).toBeGreaterThan(0);
  for (const title of titles) expect(title).toMatch(/Platform Engineer/);

  await page.goto("/jobs?work_mode=on_site");
  await page.locator("details.pop > summary", { hasText: "Arrangement (1)" }).click();
  await expect(page.getByRole("checkbox", { name: "On-site" })).toBeChecked();
  const cards = page.locator(".job-list > li");
  expect(await cards.count()).toBeGreaterThan(0);
  for (const text of await cards.allInnerTexts()) expect(text).toMatch(/On-site/i);

  await page.goto("/jobs?q=product+designer");
  await page.locator(".job-list").getByRole("link", { name: "Product Designer" }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Product Designer");
  // Fixture data is labelled synthetic and never published as JobPosting data.
  await expect(page.getByText("Synthetic test data — not a real job").first()).toBeVisible();
  await expect(page.locator('script[type="application/ld+json"]')).toHaveCount(0);

  await page.goto("/jobs/00000000-0000-4000-8000-000000000000");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/not found/i);
});

test("preferences drive real recommendations; jobs can be saved and unsaved", async ({ page }) => {
  await newAccount(page, "prefs", "/preferences");
  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Platform roles");
  await page.getByLabel("Job titles").fill("Platform Engineer");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(statusText(page)).toHaveText("Profile created.");

  await page.goto("/matches");
  await page.getByRole("button", { name: "Recalculate matches" }).click();
  await expect(statusText(page)).toContainText(/Updated: \d+ match/);
  const items = page.locator(".job-list > li");
  await expect(items.first()).toBeVisible();
  await expect(items.first()).toContainText("Platform Engineer");
  await expect(
    items.first().getByRole("img", { name: /^Match score \d+ out of 100$/ }),
  ).toBeVisible();

  await items.first().getByRole("link").first().click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Platform Engineer");
  const title = await page.getByRole("heading", { level: 1 }).innerText();
  await page.getByRole("button", { name: "Save job" }).click();
  await expect(page.getByRole("button", { name: "Saved ✓" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.goto("/saved");
  await expect(page.locator(".job-list > li")).toHaveCount(1);
  await expect(page.locator(".job-list > li")).toContainText(title);

  await page.locator(".job-list > li").getByRole("link", { name: title }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
  await page.waitForLoadState("networkidle");
  await page.getByRole("button", { name: "Saved ✓" }).click();
  await expect(page.getByRole("button", { name: "Save job" })).toBeVisible();
  await page.goto("/saved");
  await expect(page.locator(".job-list > li")).toHaveCount(0);
});

test("alert settings, Telegram linking, and no alerts for synthetic listings", async ({
  page,
  request,
}) => {
  await newAccount(page, "alerts", "/account", { linked: false });
  // Unlinked: product pages are closed and point to Telegram onboarding.
  await page.goto("/preferences");
  await page.waitForURL("**/telegram?next=%2Fpreferences");
  await expect(page.getByTestId("telegram-onboarding")).toBeVisible();
  // The API refuses alerts without a linked Telegram channel.
  const refusedAlerts = await proxy(page, "me/notifications/settings", {
    method: "PATCH",
    body: { enabled: true },
  });
  expect(refusedAlerts.status).toBeGreaterThanOrEqual(400);

  // Link exactly as production does: a one-time code, confirmed by a webhook update.
  const link = await proxy(page, "me/telegram/link", { method: "POST" });
  expect(link.status).toBe(201);
  const chatId = 700_000 + Math.floor(Math.random() * 100_000);
  const update = (text: string, updateId: number) => ({
    ...telegramUpdate(chatId, text),
    update_id: updateId,
  });
  const secret = INTEGRATION_API_ENV.TELEGRAM_WEBHOOK_SECRET;
  const refused = await request.post(`${API}/v1/telegram/webhook`, {
    headers: { "X-Telegram-Bot-Api-Secret-Token": "wrong-secret" },
    data: update(`/start ${link.body.code}`, chatId),
  });
  expect(refused.status()).toBe(401);
  const accepted = await request.post(`${API}/v1/telegram/webhook`, {
    headers: { "X-Telegram-Bot-Api-Secret-Token": secret },
    data: update(`/start ${link.body.code}`, chatId),
  });
  expect(accepted.status()).toBe(200);
  expect((await proxy(page, "me/telegram")).body.linked).toBe(true);
  // A reused challenge is refused: the account stays linked to this chat only.
  const replay = await request.post(`${API}/v1/telegram/webhook`, {
    headers: { "X-Telegram-Bot-Api-Secret-Token": secret },
    data: { ...telegramUpdate(chatId + 1, `/start ${link.body.code}`), update_id: chatId + 7 },
  });
  expect(replay.status()).toBe(200);

  await page.goto("/preferences");
  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Data roles");
  await page.getByLabel("Job titles").fill("Data Engineer");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(statusText(page)).toHaveText("Profile created.");

  await page.goto("/notifications");
  await expect(page.getByText("No alerts yet.")).toBeVisible();
  await page.reload();
  await page.getByLabel("Send me job alerts on Telegram").check();
  await page.getByLabel("Minimum match score").fill("40");
  await page.getByRole("button", { name: "Save alert settings" }).click();
  await expect(statusText(page).first()).toContainText(/saved/i);
  await page.reload();
  await expect(page.getByLabel("Minimum match score")).toHaveValue("40");
  await expect(page.getByLabel("Send me job alerts on Telegram")).toBeChecked();

  // The bot's link confirmation went out through the real Telegram client.
  type Sent = { chat_id: number | string; text: string }[];
  const sentTo = async () =>
    ((await (await request.get(`http://127.0.0.1:${TELEGRAM_PORT}/__sent`)).json()) as Sent).filter(
      (m) => Number(m.chat_id) === chatId,
    );
  const afterLink = await sentTo();
  expect(afterLink.length).toBeGreaterThan(0);

  // The real worker runs every due task (matching, alert generation, delivery).
  // The catalogue is synthetic fixture data, and alerts are never generated for
  // synthetic listings, so no alert may be queued or sent: an honest empty history.
  python(["-m", "screed_api.worker.cli", "once"]);
  // The worker did compute strong matches above the alert threshold...
  const matches = await proxy(page, "me/recommendations?min_score=40");
  expect(matches.status).toBe(200);
  expect(matches.body.items.length).toBeGreaterThan(0);
  expect(
    matches.body.items.every((m: { job: { is_synthetic: boolean } }) => m.job.is_synthetic),
  ).toBe(true);
  // ...and still no alert exists, because every one of them is synthetic.
  await page.reload();
  await expect(page.getByText("No alerts yet.")).toBeVisible();
  expect((await proxy(page, "me/notifications")).body.items).toEqual([]);
  expect(await sentTo()).toHaveLength(afterLink.length);
});

test("account export contains the account's data; deletion needs the password", async ({
  page,
}) => {
  const email = await newAccount(page, "export", "/jobs");
  await page.goto("/jobs?q=product+designer");
  await page.locator(".job-list").getByRole("link", { name: "Product Designer" }).first().click();
  await page.getByRole("button", { name: "Save job" }).click();
  await expect(page.getByRole("button", { name: "Saved ✓" })).toBeVisible();

  await page.goto("/account");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export my data" }).click();
  const file = await download;
  const exported = JSON.parse(await readFile((await file.path())!, "utf8"));
  expect(JSON.stringify(exported)).toContain(email);
  expect(exported.saved_jobs).toHaveLength(1);
  expect(exported).toHaveProperty("notification_settings");
  expect(JSON.stringify(exported)).not.toMatch(/password_hash|argon2|token_hash/i);

  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete your account?" });
  await dialog.getByLabel("Password").fill("not my password at all");
  await dialog.getByRole("button", { name: /Delete/ }).click();
  await expect(dialog.getByRole("alert")).toContainText("Password is incorrect");
  await dialog.getByLabel("Password").fill(PASSWORD);
  await dialog.getByRole("button", { name: /Delete/ }).click();
  await expect(page.getByRole("link", { name: "Sign in", exact: true })).toBeVisible();

  await page.goto("/login");
  await page.locator("details.auth__alt > summary").click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(alertText(page)).toContainText("Invalid email or password");
});

test("a Telegram-only account: sign in, export, sign out, delete, on every device", async ({
  page,
  context,
  browser,
}) => {
  // Signed as Telegram signs it, with the suite's own bot token: the real API verifies it.
  const telegramId = 910_000 + Math.floor(Math.random() * 80_000);
  const signedIn = async (target: Page) => {
    const fields: Record<string, string> = {
      auth_date: String(Math.floor(Date.now() / 1000)),
      query_id: "integration",
      user: JSON.stringify({ id: telegramId, first_name: "Synthetic" }),
    };
    const key = createHmac("sha256", "WebAppData")
      .update(INTEGRATION_API_ENV.TELEGRAM_BOT_TOKEN)
      .digest();
    const text = Object.keys(fields)
      .sort()
      .map((name) => `${name}=${fields[name]}`)
      .join("\n");
    const hash = createHmac("sha256", key).update(text).digest("hex");
    await target.goto("/jobs");
    return target.evaluate(
      async (init_data) =>
        (
          await fetch("/api/auth/telegram", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
            body: JSON.stringify({ init_data }),
          })
        ).status,
      new URLSearchParams({ ...fields, hash }).toString(),
    );
  };
  const held = async () => (await context.cookies()).filter((c) => c.name === "screed_session");

  expect(await signedIn(page)).toBe(200);
  await page.goto("/account");
  await page.locator("details.pop > summary", { hasText: "Account" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL((url) => url.pathname === "/");
  expect(await held()).toEqual([]);

  expect(await signedIn(page)).toBe(200);
  const other = await (await browser.newContext()).newPage();
  expect(await signedIn(other)).toBe(200);
  const exported = await proxy(page, "me/export");
  expect(exported.body.account).toMatchObject({ email: null, has_password: false });
  expect(exported.body.sign_in.identities).toMatchObject([
    { provider: "telegram", provider_subject: String(telegramId) },
  ]);
  expect(exported.body.sessions).toHaveLength(3);

  await page.goto("/account");
  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete your account?" });
  await dialog.getByLabel("Type DELETE to confirm").fill("DELETE");
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  await page.waitForURL((url) => url.pathname === "/");
  expect(await held()).toEqual([]);
  // The other device still holds its cookie, and is asked to sign in, not sent in circles.
  await other.goto("/account");
  await other.waitForURL("**/login?next=%2Faccount");
  await other.context().close();
});

test("expired sessions and other users' data are refused", async ({ page, browser }) => {
  const owner = await newAccount(page, "owner", "/preferences");
  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Private profile");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(statusText(page)).toHaveText("Profile created.");
  const profiles = await proxy(page, "me/preferences");
  const profileId = (profiles.body.items ?? profiles.body)[0].id as string;

  // Another account cannot read or change it (404: existence is not revealed).
  const other = await browser.newPage();
  await newAccount(other, "intruder");
  expect((await proxy(other, `me/preferences/${profileId}`)).status).toBe(404);
  expect((await proxy(other, `me/preferences/${profileId}`, { method: "DELETE" })).status).toBe(
    404,
  );
  await other.close();

  // A session that expires server-side is rejected and the visitor is sent to sign in.
  python(["scripts/integration_db.py", "expire-sessions", owner]);
  expect((await proxy(page, "me")).status).toBe(401);
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole("heading", { name: /Sign in/i })).toBeVisible();
});

test("API validation errors are shown and the user can recover", async ({ page }) => {
  await page.goto("/register");
  await page.locator("details.auth__alt > summary").click();
  await page.getByLabel("Email").fill("not-an-email@");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  // Bypass the browser's own email check so the API's validation answers.
  await page.locator("form").evaluate((form) => form.setAttribute("novalidate", ""));
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(alertText(page)).toBeVisible();
  await expect(alertText(page)).not.toContainText(/Traceback|sqlalchemy|Internal/i);

  const email = newEmail("recover");
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(statusText(page)).toContainText("account is ready");

  await signIn(page, email, "/account");
  const invalid = await proxy(page, "me/notifications/settings", {
    method: "PATCH",
    body: { min_score: 1000 },
  });
  expect(invalid.status).toBe(422);
  const valid = await proxy(page, "me/notifications/settings", {
    method: "PATCH",
    body: { min_score: 60 },
  });
  expect(valid.status).toBe(200);
  expect(valid.body.min_score).toBe(60);
});

test("searches can be saved, managed and isolated; listings can be reported", async ({
  page,
  browser,
}) => {
  await newAccount(page, "searcher", "/jobs");
  await page.goto("/jobs?q=designer&work_mode=on_site");
  await page.getByLabel("Name for this search").fill("On-site design");
  await page.getByRole("button", { name: "Save search" }).click();
  await expect(statusText(page)).toContainText("Search saved");
  // The same name again is refused with a readable message.
  await page.getByRole("button", { name: "Save search" }).click();
  await expect(statusText(page)).toContainText("exists");

  await page.goto("/searches");
  await expect(page.getByRole("link", { name: "On-site design" })).toBeVisible();
  await page.getByLabel("Alerts").uncheck();
  await expect(statusText(page)).toContainText("Alerts off");
  const listed = await proxy(page, "me/saved-searches");
  expect(listed.status).toBe(200);
  expect(listed.body[0]).toMatchObject({
    name: "On-site design",
    alerts_enabled: false,
    query: { q: "designer", work_modes: ["on_site"] },
  });
  await page.getByRole("link", { name: "On-site design" }).click();
  await expect(page).toHaveURL(/q=designer/);

  // Another account cannot see or change it.
  const other = await browser.newContext();
  const otherPage = await other.newPage();
  await newAccount(otherPage, "other-searcher", "/searches");
  await expect(otherPage.getByText("No saved searches yet")).toBeVisible();
  const foreign = await proxy(otherPage, `me/saved-searches/${listed.body[0].id}`, {
    method: "DELETE",
  });
  expect(foreign.status).toBe(404);
  await other.close();

  // Report a listing from its detail page.
  await page.goto("/jobs?q=designer");
  await page.locator(".job-list").getByRole("link", { name: "Product Designer" }).first().click();
  await page.locator(".job-bar summary").click();
  await page.getByRole("button", { name: "Report a problem" }).click();
  await page.getByLabel("Reason").selectOption("expired");
  await page.getByRole("button", { name: "Send report" }).click();
  await expect(statusText(page)).toContainText("review this listing");

  await page.goto("/searches");
  await page.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByText("No saved searches yet")).toBeVisible();
});

test("an opened application link is remembered by the real API, not as an application", async ({
  page,
  context,
}) => {
  await context.route(
    (url) => url.hostname !== "localhost" && url.hostname !== "127.0.0.1",
    (route) => route.fulfill({ contentType: "text/html", body: "<title>Elsewhere</title>" }),
  );
  await newAccount(page, "links", "/jobs");
  await page.locator(".job-list > li").first().getByRole("link").first().click();
  await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/);
  await page.waitForLoadState("networkidle");
  const apply = page.locator("#job-apply");
  const href = await apply.getAttribute("href");
  const saved = page.waitForResponse((r) => r.url().includes("/me/application-links/"));
  await apply.click();
  expect((await saved).status()).toBe(200);
  const list = await proxy(page, "me/application-links");
  expect(list.body.items).toHaveLength(1);
  expect(list.body.items[0].apply_url).toBe(href);
  expect(list.body.items[0].job.id).toBe(page.url().split("/").pop());
  expect((await proxy(page, "me/applications")).body.items).toEqual([]);
});

test("application workspace against the real API: track, history, ownership", async ({
  page,
  browser,
}) => {
  await newAccount(page, "apps", "/jobs");
  await page.locator(".job-list > li").first().getByRole("link").first().click();
  await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/);
  const title = await page.getByRole("heading", { level: 1 }).innerText();
  await page.waitForLoadState("networkidle");
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  const appUrl = page.url();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
  await expect(page.locator(".job-hero")).toContainText("Not sent");
  await page.getByLabel("How you applied").first().selectOption("company_site");
  await page.getByRole("button", { name: "I applied" }).click();
  await expect(page.locator(".job-hero")).toContainText("company website");
  await page.getByLabel("Current status").selectOption("interview");
  const history = page.getByRole("list", { name: "Application history" });
  await expect(history).toContainText("Preparing → Applied");
  await expect(history).toContainText("Applied → Interview");
  const id = appUrl.split("/").pop() as string;
  const again = await proxy(page, "me/applications", {
    method: "POST",
    body: { job_id: (await proxy(page, `me/applications/${id}`)).body.job_id },
  });
  expect(again.status).toBe(409);
  expect(again.body.existing_application_id).toBe(id);
  const exported = await proxy(page, "me/export");
  expect(exported.body.applications).toHaveLength(1);

  // Closed, set aside, and tried again: both attempts are kept.
  await page.getByLabel("Current status").selectOption("rejected");
  await page.getByRole("button", { name: "Archive", exact: true }).click();
  await expect(page.getByRole("heading", { name: "This application is archived" })).toBeVisible();
  await page.getByRole("button", { name: "Apply again" }).click();
  await expect(page).not.toHaveURL(appUrl);
  await expect(page.getByRole("region", { name: "Other attempts at this job" })).toContainText(
    "Rejected (archived)",
  );
  expect((await proxy(page, "me/applications?archived=true")).body.total).toBe(1);
  expect((await proxy(page, "me/applications/analytics")).body.total).toBe(1);

  // Another user cannot open it.
  const other = await browser.newPage();
  await newAccount(other, "apps-other", "/applications");
  expect((await proxy(other, `me/applications/${id}`)).status).toBe(404);
  const response = await other.goto(appUrl);
  expect(response?.status()).toBe(404);
  await other.close();
});

test("capture against the real API: text and file, review, activity, calendar, ownership", async ({
  page,
  browser,
}) => {
  await newAccount(page, "capture", "/applications/new");
  const before = (await proxy(page, "jobs?limit=1")).body;
  await page
    .getByLabel("Link to the vacancy")
    .fill("https://careers.example.com/jobs/42?utm_source=x");
  await page
    .getByLabel("Text of the vacancy")
    .fill(
      [
        "Job title: Payroll Analyst",
        "Company: Zenith Foods",
        "Location: Accra, Ghana",
        "Application deadline: 15 January 2030",
        "Requirements:",
        "- Two years of payroll work",
        "- Excel",
      ].join("\n"),
    );
  await page.getByRole("button", { name: "Read the vacancy" }).click();
  await expect(page).toHaveURL(/\/applications\/capture\/[0-9a-f-]{36}$/);
  const draft = page.url();
  await expect(page.getByLabel("Job title *")).toHaveValue("Payroll Analyst");
  await expect(page.getByLabel("Company *")).toHaveValue("Zenith Foods");
  await expect(page.getByLabel("Last day to apply")).toHaveValue("2030-01-15");
  await expect(page.getByLabel("What they ask for")).toHaveValue(
    "Two years of payroll work\nExcel",
  );
  await expect(page.getByLabel("Pay, as written")).toHaveValue("");
  expect((await proxy(page, "me/applications")).body.total).toBe(0);
  await page.getByLabel("Location").fill("Accra");
  await page.getByRole("button", { name: "Save to my applications" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  const appUrl = page.url();
  const id = appUrl.split("/").pop() as string;
  const saved = (await proxy(page, `me/applications/${id}`)).body;
  expect(saved).toMatchObject({ job_id: null, applied_on: null, location: "Accra" });
  expect(saved.vacancy.provenance.requirements.origin).toBe("extracted");
  expect((await proxy(page, "jobs?limit=1")).body.total).toBe(before.total); // still private

  // Someone writes, an assessment is set, and both are in the history and the calendar.
  await page.getByText("Add a contact").click();
  const add = page.getByRole("form", { name: "Add a contact" });
  await add.getByLabel("Name").fill("Grace");
  await add.getByLabel("Email").fill("grace@example.com");
  await add.getByRole("button", { name: "Add contact" }).click();
  await expect(add).toHaveCount(0);
  await page.getByText("Record what happened", { exact: true }).click();
  const log = page.getByRole("form", { name: "Record what happened" });
  await log.getByLabel("With").selectOption({ label: "Grace" });
  await log.getByLabel("Note").fill("Asked for a call");
  await log.getByRole("button", { name: "Add to history" }).click();
  const history = page.getByRole("list", { name: "Application history" });
  await expect(history).toContainText("Email received, Grace");
  await history.getByText("Correct Email received").click();
  const fix = page.getByRole("form", { name: "Correct Email received" });
  await fix.getByLabel("Note").fill("Asked for a video call");
  await fix.getByRole("button", { name: "Save correction" }).click();
  await expect(history).toContainText("Corrected once");
  await expect(history).toContainText("Asked for a video call");
  await page.getByText("Schedule an interview or assessment").click();
  await page.getByLabel("Date and time *").fill("2030-01-10T10:30");
  await page.getByLabel("Type").selectOption("assessment");
  await page.getByRole("button", { name: "Add interview" }).click();
  await expect(page.getByLabel("Current status")).toHaveValue("assessment");
  await page.goto("/applications/calendar?month=2030-01");
  await expect(page.getByRole("link", { name: "Assessment: Zenith Foods" })).toBeVisible();
  await page.goto("/applications?view=timeline&what=contact");
  await expect(page.getByRole("list", { name: "Timeline of all applications" })).toContainText(
    "Asked for a video call",
  );

  // A PDF takes the upload route, and a second save of the same vacancy is refused.
  const pdf = python([
    "-c",
    "import sys,base64; sys.path.insert(0,'tests'); from resume_fixtures import make_pdf; print(base64.b64encode(make_pdf('Job title: Payroll Analyst\\nCompany: Zenith Foods\\nWe are looking for a careful analyst for our payroll team in Accra.')).decode())",
  ]).trim();
  await page.goto("/applications/new");
  await page.getByLabel("Or a file or screenshot").setInputFiles({
    name: "vacancy.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from(pdf, "base64"),
  });
  await page.getByRole("button", { name: "Read the vacancy" }).click();
  await expect(page.getByLabel("Company *")).toHaveValue("Zenith Foods");
  await expect(page.getByText("You already track what looks like the same")).toBeVisible();
  await page.getByRole("button", { name: "Save to my applications" }).click();
  await expect(alertText(page).filter({ hasText: "already track" })).toBeVisible();

  // The confirmed draft leads to its application; another user reaches neither.
  await page.goto(draft);
  await expect(page).toHaveURL(appUrl);
  const other = await browser.newPage();
  await newAccount(other, "capture-other", "/applications");
  expect((await other.goto(draft))?.status()).toBe(404);
  const event = saved.events[0].id;
  for (const [path, body] of [
    [`${id}/activity`, { kind: "call" }],
    [`${id}/contacts`, { name: "x" }],
    [`${id}/events/${event}/correct`, { note: "x" }],
  ] as const)
    expect((await proxy(other, `me/applications/${path}`, { method: "POST", body })).status).toBe(
      404,
    );
  expect((await proxy(other, "me/applications/activity")).body.total).toBe(0);
  await other.close();
});

test("resume import against the real API: parse, review, profile, export, deletion", async ({
  page,
  browser,
}) => {
  // A synthetic resume built by the API's own test fixture (no real personal data).
  const pdf = Buffer.from(
    python([
      "-c",
      "import sys,base64; sys.path.insert(0,'tests'); from resume_fixtures import SAMPLE_RESUME, make_pdf; print(base64.b64encode(make_pdf(SAMPLE_RESUME)).decode())",
    ]).trim(),
    "base64",
  );
  await newAccount(page, "resume", "/profile/resume");
  const upload = async () => {
    await page.getByLabel(/Resume file/).setInputFiles({
      name: "alex-cv.pdf",
      mimeType: "application/pdf",
      buffer: pdf,
    });
    await page.getByRole("button", { name: "Import resume" }).click();
  };
  await upload();
  await expect(page).toHaveURL(/\/profile\/resume\/[0-9a-f-]{36}$/);
  const resumeId = page.url().split("/").pop()!;

  // Contact details are never extracted; detected items wait for review.
  const detail = await proxy(page, `me/resumes/${resumeId}`);
  expect(detail.status).toBe(200);
  expect(JSON.stringify(detail.body)).not.toContain("alex@example.invalid");
  // Random record ids and times can hold the same four digits as the phone number.
  const withoutIds = JSON.stringify(detail.body).replace(
    /[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|\.\d{1,6}Z/g,
    "",
  );
  expect(withoutIds).not.toContain("7946");
  expect(detail.body.items.every((i: { decision: string }) => i.decision === "pending")).toBe(true);
  const before = await proxy(page, "me/profile/experience");
  expect(before.body).toEqual([]);

  const role = page.getByRole("listitem", { name: /Experience: Senior Backend Engineer/ });
  await role.getByRole("button", { name: "Accept" }).click();
  await expect(role).toContainText("Added to your profile");
  const python_ = page.getByRole("listitem", { name: "Skill: python" });
  await python_.getByRole("button", { name: "Accept" }).click();
  await expect(python_).toContainText("Added to your profile");

  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Finish review" }).click();
  await expect(page.getByText("Review finished")).toBeVisible();

  const experience = await proxy(page, "me/profile/experience");
  expect(experience.body).toHaveLength(1);
  expect(experience.body[0].source).toBe("resume");
  const skills = await proxy(page, "me/profile/skills");
  expect(skills.body.map((s: { skill_key: string }) => s.skill_key)).toContain("python");

  // The same file is recognised as a duplicate.
  await page.goto("/profile/resume");
  await upload();
  await expect(alertText(page)).toContainText("already imported");

  // Other users cannot see it.
  const other = await browser.newPage();
  await newAccount(other, "resume-other", "/profile");
  expect((await proxy(other, `me/resumes/${resumeId}`)).status).toBe(404);
  await other.close();

  // Export carries the profile; deleting the resume can remove what it added.
  const exported = await proxy(page, "me/export");
  expect(exported.body.candidate_profile.resumes).toHaveLength(1);
  expect(JSON.stringify(exported.body)).not.toContain("alex@example.invalid");
  const removed = await proxy(page, `me/resumes/${resumeId}?remove_records=true`, {
    method: "DELETE",
  });
  expect(removed.status).toBe(204);
  expect((await proxy(page, "me/profile/experience")).body).toEqual([]);
});

test("interview preparation against the real API: plan, STAR answer, practice, isolation", async ({
  page,
  browser,
}) => {
  await newAccount(page, "prep", "/jobs");
  await page.locator(".job-list > li").first().getByRole("link").first().click();
  await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/);
  await page.waitForLoadState("networkidle");
  await page.getByRole("button", { name: "Prepare for interview" }).click();
  await expect(page).toHaveURL(/\/prep\/[0-9a-f-]{36}$/);
  const planUrl = page.url();
  const planId = planUrl.split("/").pop() as string;
  await expect(page.getByText(/not by AI/)).toBeVisible();

  const plan = (await proxy(page, `me/prep/plans/${planId}`)).body;
  expect(plan.generator).toBe("prep-rules-1");
  expect(plan.questions.length).toBeGreaterThan(0);
  for (const q of plan.questions) expect(q.rationale).toBeTruthy();

  // A STAR draft with coaching notes, then linked to a question.
  const answer = await proxy(page, "me/prep/answers", {
    method: "POST",
    body: { title: "Integration draft", situation: "A legacy service failed weekly." },
  });
  expect(answer.status).toBe(201);
  expect(answer.body.feedback.some((n: { status: string }) => n.status === "improve")).toBe(true);
  const linked = await proxy(page, `me/prep/questions/${plan.questions[0].id}/answer`, {
    method: "PUT",
    body: { answer_id: answer.body.id },
  });
  expect(linked.status).toBe(200);

  // Practice from the plan page.
  await page.reload();
  await page.getByRole("button", { name: "Start practice" }).click();
  await expect(page).toHaveURL(/\/prep\/practice\/[0-9a-f-]{36}$/);
  await page.getByLabel("Your answer").fill("I rebuilt the deployment pipeline and cut failures.");
  await page.getByRole("button", { name: /Save and next|^Save$/ }).click();
  await expect(page.getByText("Response saved.")).toBeVisible();

  const exported = await proxy(page, "me/export");
  expect(exported.body.interview_preparation.plans).toHaveLength(1);
  expect(exported.body.interview_preparation.answers).toHaveLength(1);

  // Another user cannot see any of it.
  const other = await browser.newPage();
  await newAccount(other, "prep-other", "/prep");
  expect((await proxy(other, `me/prep/plans/${planId}`)).status).toBe(404);
  expect((await proxy(other, `me/prep/answers/${answer.body.id}`)).status).toBe(404);
  expect((await other.goto(planUrl))?.status()).toBe(404);
  await other.close();
});

test("from applied to offer against the real API: follow-up, interview, preparation, isolation", async ({
  page,
  browser,
}) => {
  await newAccount(page, "lifecycle", "/applications");
  const ago = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();
  const make = (company_name: string) =>
    proxy(page, "me/applications", {
      method: "POST",
      body: { company_name, job_title: "Payroll Analyst", applied_on: ago(20).slice(0, 10) },
    });
  const id = (await make("Zenith Foods")).body.id as string;
  const url = `/applications/${id}`;
  await page.goto(url);
  const section = page.getByRole("region", { name: "Follow-up", exact: true });
  const suggested = section.getByRole("group", { name: "Suggested follow-up" });
  await expect(suggested).toContainText("general guidance");

  // Accepting it makes one reminder, however often the application is saved after that.
  await suggested.getByRole("button", { name: /^(Remind me|Plan for)/ }).click();
  await expect(suggested).toHaveCount(0);
  const reminders = async () =>
    (await proxy(page, `me/applications/${id}`)).body.reminders.filter(
      (r: { kind: string }) => r.kind === "follow_up",
    );
  expect(await reminders()).toHaveLength(1);
  await proxy(page, `me/applications/${id}`, { method: "PATCH", body: { notes: "x" } });
  expect(await reminders()).toHaveLength(1);

  // A message from recorded facts, kept as a draft, then recorded as sent by the user.
  await section.getByText("Write the message").click();
  await section.getByRole("button", { name: "Write a message" }).click();
  const message = section.getByRole("form", { name: "Your message" });
  await expect(message.getByLabel("Message")).toHaveValue(/Payroll Analyst[\s\S]*Zenith Foods/);
  await message.getByRole("button", { name: "Save draft" }).click();
  await expect(section).toContainText("Draft saved.");
  await proxy(page, `me/applications/${id}/follow-up`, {
    method: "POST",
    body: { outcome: "sent", channel: "email" },
  });
  const answered = await proxy(page, `me/applications/${id}/activity`, {
    method: "POST",
    body: { kind: "email", direction: "received", reply_by: "2030-02-01" },
  });
  expect(answered.body.follow_up.sent[0].answered_at).toBeTruthy();
  // The day after their date is a Saturday, so the suggestion is for the Monday.
  expect(answered.body.follow_up.suggestion.on).toBe("2030-02-04");

  // An interview typed in the invitation's time zone is stored in UTC, moved and reviewed.
  await page.reload();
  const interviews = page.getByRole("region", { name: "Interviews and assessments" });
  await interviews.getByText("Schedule an interview").click();
  await interviews.getByLabel("Date and time *").fill("2030-07-04T10:30");
  await interviews.getByLabel("Time zone in the invitation").fill("Asia/Tokyo");
  await interviews.getByRole("button", { name: "Add interview" }).click();
  await expect(interviews).toContainText("4 Jul 2030, 10:30 in Asia/Tokyo");
  const booked = (await proxy(page, `me/applications/${id}`)).body.interviews[0];
  expect(new Date(booked.scheduled_at).toISOString()).toBe("2030-07-04T01:30:00.000Z");
  const round = `me/applications/${id}/interviews/${booked.id}`;
  const early = await proxy(page, `${round}/review`, { method: "PUT", body: { rating: 4 } });
  expect(early).toMatchObject({ status: 409, body: { code: "interview_not_over" } });
  await proxy(page, round, {
    method: "PATCH",
    body: { scheduled_at: ago(1), reason: "They were free sooner" },
  });
  await page.reload();
  await interviews.getByText("Review how it went").click();
  await interviews.getByLabel("How did it go?").selectOption("4");
  await interviews.getByLabel("What they asked").fill("Why payroll?");
  await interviews.getByRole("button", { name: "Save review" }).click();
  await expect(interviews).toContainText("Well (4 of 5)");
  await expect(page.getByRole("list", { name: "Application history" })).toContainText(
    "They were free sooner",
  );

  // Preparation has no requirements until the user supplies a description.
  await page.getByRole("button", { name: /Prepare|preparation plan/i }).click();
  await expect(page).toHaveURL(/\/prep\/[0-9a-f-]{36}$/);
  const planUrl = page.url();
  const plan = `me/prep/plans/${planUrl.split("/").pop()}`;
  await expect(page.getByRole("group", { name: "The job description" })).toBeVisible();
  expect((await proxy(page, plan)).body.fit.items).toEqual([]);
  await proxy(page, `me/applications/${id}/vacancy`, {
    method: "PATCH",
    body: { requirements: ["Two years of payroll work"], skills: ["Excel"] },
  });
  await proxy(page, `${plan}/refresh`, { method: "POST" });
  await page.reload();
  const fit = page.getByRole("group", { name: "Your fit for this role" });
  await expect(fit).toContainText("Excel");
  await expect(fit).toContainText("0 you can show"); // nothing is in the profile
  const unsourced = await proxy(page, `${plan}/notes`, {
    method: "POST",
    body: { kind: "research", text: "They grew last year" },
  });
  expect(unsourced.status).toBe(422);

  // Two offers side by side.
  const second = (await make("Globex")).body.id as string;
  for (const [app, body] of [
    [id, { amount: "850000", currency: "NGN", pay_period: "month", respond_by: "2030-02-01" }],
    [second, { amount: "30", currency: "USD", pay_period: "hour" }],
  ] as const)
    expect(
      (await proxy(page, `me/applications/${app}/offer`, { method: "PUT", body })).status,
    ).toBe(200);
  await page.goto("/applications/offers");
  const table = page.getByRole("region", { name: "Your offers" });
  await expect(table).toContainText("NGN 10,200,000");
  await expect(table.getByRole("columnheader")).toHaveCount(2);
  expect((await proxy(page, `me/applications/${id}`)).body.status).toBe("offer");

  const exported = JSON.stringify((await proxy(page, "me/export")).body);
  for (const kept of ["Why payroll?", "850000", "They were free sooner"])
    expect(exported).toContain(kept);

  // None of it can be read or changed by another user.
  const other = await browser.newPage();
  await newAccount(other, "lifecycle-other", "/applications/offers");
  await expect(other.getByText("No offers yet")).toBeVisible();
  for (const [path, method, body] of [
    [`me/applications/${id}/offer`, "PUT", { amount: "1", currency: "USD" }],
    [`me/applications/${id}/offer`, "DELETE", undefined],
    [`me/applications/${id}/follow-up/message`, "GET", undefined],
    [`me/applications/${id}/follow-up/draft`, "PUT", { subject: "x", body: "x" }],
    [`${round}/review`, "PUT", { rating: 1 }],
    [`${plan}/notes`, "POST", { kind: "ask", text: "x" }],
  ] as const)
    expect((await proxy(other, path, { method, body })).status, `${method} ${path}`).toBe(404);
  expect((await other.goto(url))?.status()).toBe(404);
  await other.close();
});

test("career documents against the real API: build, edit, version, download, submit, isolation", async ({
  page,
  browser,
}) => {
  await newAccount(page, "docs", "/jobs");
  const experience = await proxy(page, "me/profile/experience", {
    method: "POST",
    body: {
      title: "Software Engineer",
      company: "Example Ltd",
      achievements: ["Built the billing API"],
    },
  });
  expect(experience.status).toBe(201);
  await page.locator(".job-list > li").first().getByRole("link").first().click();
  await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/);
  await page.waitForLoadState("networkidle");
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  const appId = page.url().split("/").pop() as string;

  await page.getByRole("button", { name: "Create tailored resume" }).click();
  await expect(page).toHaveURL(/\/documents\/[0-9a-f-]{36}$/);
  const docId = page.url().split("/").pop() as string;
  const doc = (await proxy(page, `me/documents/${docId}`)).body;
  expect(doc.application_id).toBe(appId);
  const lines = doc.current.content.sections
    .flatMap((s: { entries: { lines: { text: string; source: unknown }[] }[] }) => s.entries)
    .flatMap((e: { lines: { text: string; source: unknown }[] }) => e.lines);
  const built = lines.find((l: { text: string }) => l.text === "Built the billing API");
  expect(built?.source).toBeTruthy();

  // Edit in the browser: a new version; the first stays as it was.
  await page
    .getByRole("textbox", { name: /Experience, .*line 1/ })
    .first()
    .fill("Built and ran the billing API");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByRole("status")).toContainText("Saved as a new version.");
  const after = (await proxy(page, `me/documents/${docId}`)).body;
  expect(after.versions).toHaveLength(2);

  // Downloads are real files with no private notes.
  const pdf = await page.request.get(
    `/api/proxy/me/documents/${docId}/versions/${after.current.id}/export?format=pdf`,
  );
  expect(pdf.status()).toBe(200);
  expect(pdf.headers()["content-type"]).toContain("application/pdf");
  expect((await pdf.body()).subarray(0, 5).toString()).toBe("%PDF-");
  const docx = await page.request.get(
    `/api/proxy/me/documents/${docId}/versions/${after.current.id}/export?format=docx`,
  );
  expect(docx.status()).toBe(200);
  expect((await docx.body()).subarray(0, 2).toString()).toBe("PK");

  // Record the submitted version against the application.
  const selected = await proxy(page, `me/documents/applications/${appId}/resume`, {
    method: "PUT",
    body: { version_id: after.current.id },
  });
  expect(selected.status).toBe(200);
  expect((await proxy(page, `me/documents/${docId}`, { method: "DELETE" })).status).toBe(409);
  const exported = await proxy(page, "me/export");
  expect(exported.body.career_documents.documents).toHaveLength(1);

  // Another user cannot see or download any of it.
  const other = await browser.newPage();
  await newAccount(other, "docs-other", "/documents");
  expect((await proxy(other, `me/documents/${docId}`)).status).toBe(404);
  const stolen = await other.request.get(
    `/api/proxy/me/documents/${docId}/versions/${after.current.id}/export?format=pdf`,
  );
  expect(stolen.status()).toBe(404);
  expect((await proxy(other, `me/documents/applications/${appId}`)).status).toBe(404);
  await other.close();
});
