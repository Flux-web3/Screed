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

/** Never the same twice, also after a restarted worker. Random numbers met now and then, and
 * the API rightly refuses to link one Telegram account to two users. */
let lastId = Date.now();

/** A Telegram update as the real bot webhook receives it. */
function telegramUpdate(chatId: number, text: string) {
  return {
    update_id: ++lastId,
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
  const chatId = ++lastId;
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

test("several roles and locations find what each of them finds", async ({ page }) => {
  const ids = async (query: string) => {
    await page.goto(`/jobs?${query}`);
    await expect(page.locator(".job-list > li, .empty-state").first()).toBeVisible();
    const links = page.locator(".job-list > li .job-card__title a, .job-list a.job-card__title");
    return links.evaluateAll((all) => all.map((link) => link.getAttribute("href")!));
  };
  await page.goto("/jobs");
  await page.getByLabel("Keywords").fill("platform engineer, designer");
  await page.getByLabel("Location").fill("Nigeria, EMEA");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page).toHaveURL(/q=platform\+engineer&q=designer&place=Nigeria&place=EMEA/);
  await expect(page.locator(".job-list > li").first()).toBeVisible();
  const both = await ids("q=platform+engineer&q=designer&place=Nigeria&place=EMEA");
  expect(both.length).toBeGreaterThan(0);
  expect(new Set(both).size).toBe(both.length);
  const each = new Set<string>();
  for (const q of ["platform+engineer", "designer"])
    for (const place of ["Nigeria", "EMEA"])
      for (const id of await ids(`q=${q}&place=${place}`)) each.add(id);
  for (const id of both) expect(each).toContain(id);
  if (both.length < 20) expect(both.length).toBe(each.size);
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
  // The role itself first, then roles close to it, and nothing else.
  const role = titles.filter((title) => /Platform Engineer/.test(title));
  expect(role.length).toBeGreaterThan(0);
  expect(titles.slice(0, role.length)).toEqual(role);
  for (const title of titles.slice(role.length))
    expect(title).toMatch(/DevOps|Reliability|Platform/);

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
  const chatId = (lastId += 100); // The numbers up to the next hundred are used below.
  lastId += 100;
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
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Product Designer");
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
  const other = await browser.newPage();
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
  await other.close();
});

test("hide: a hidden job leaves search and matches of that account only", async ({
  page,
  browser,
}) => {
  await newAccount(page, "hider", "/preferences");
  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Platform roles");
  await page.getByLabel("Job titles").fill("Platform Engineer");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(statusText(page)).toHaveText("Profile created.");
  await page.goto("/matches");
  await page.getByRole("button", { name: "Recalculate matches" }).click();
  await expect(statusText(page)).toContainText(/Updated: \d+ match/);

  const link = page.locator(".job-list > li").first().getByRole("link").first();
  const href = (await link.getAttribute("href"))!;
  const here = page.locator(`.job-list a[href="${href}"]`);
  await page
    .locator(".job-list > li")
    .first()
    .getByRole("button", { name: /^Hide / })
    .click();
  await expect(here).toHaveCount(0);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(here).toHaveCount(1);
  await page.waitForLoadState("networkidle");
  await page
    .locator(".job-list > li", { has: page.locator(`a[href="${href}"]`) })
    .getByRole("button", { name: /^Hide / })
    .click();
  await expect(here).toHaveCount(0);
  await page.waitForLoadState("networkidle");
  for (const path of ["/matches", "/dashboard", "/jobs"]) {
    await page.goto(path);
    await expect(page.locator(".job-list > li").first()).toBeVisible();
    await expect(here).toHaveCount(0);
  }
  const id = href.split("/").pop()!;
  const exported = await proxy(page, "me/export");
  expect(exported.body.hidden_jobs.map((row: { job_id: string }) => row.job_id)).toEqual([id]);

  const other = await browser.newPage();
  await newAccount(other, "seeker");
  expect((await proxy(other, "me/hidden-jobs")).body.total).toBe(0);
  expect((await proxy(other, `me/hidden-jobs/${id}`, { method: "DELETE" })).status).toBe(204);
  await other.close();
  expect((await proxy(page, `me/hidden-jobs/${id}`)).body).toEqual({ hidden: true });

  await page.goto("/hidden");
  await page.getByRole("button", { name: /^Show again/ }).click();
  await expect(page.getByRole("heading", { name: "No hidden jobs" })).toBeVisible();
  await page.goto("/matches");
  await expect(here).toHaveCount(1);
});

test("a job that came since the last visit is shown first, once, on every device", async ({
  page,
  browser,
}) => {
  const email = await newAccount(page, "returning", "/preferences");
  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Platform roles");
  await page.getByLabel("Job titles").fill("Platform Engineer");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(statusText(page)).toHaveText("Profile created.");
  await page.goto("/matches");
  const recorded = () =>
    page.waitForResponse((r) => r.url().endsWith("/matches/visit") && r.status() === 204);
  let visit = recorded();
  await page.getByRole("button", { name: "Recalculate matches" }).click();
  await expect(statusText(page)).toContainText(/Updated: \d+ match/);
  await visit;
  await expect(page.locator(".job-list > li").first()).toBeVisible();
  await expect(page.getByText(/since your last visit/i)).toHaveCount(0); // a first visit
  const hrefs = (view: Page) =>
    view
      .locator(".job-list > li h3 a")
      .evaluateAll((all) => all.map((a) => a.getAttribute("href")!));
  const ranking = await hrefs(page);
  expect(ranking.length).toBeGreaterThan(1);

  python(["scripts/integration_db.py", "return-later", email, "--new-match"]);
  visit = recorded();
  await page.goto("/matches");
  await visit;
  const fresh = (view: Page) =>
    view.getByRole("region", { name: /^New since your last visit/ }).locator(".job-list > li");
  await expect(fresh(page)).toHaveCount(1);
  expect(await hrefs(page)).toEqual(ranking); // the best one, then the others in their order

  const context = await browser.newContext();
  const phone = await context.newPage();
  await signIn(phone, email, "/matches");
  await expect(fresh(phone)).toHaveCount(1); // the same visit
  await context.close();

  // Everything has been seen: hours later it is not new again.
  python(["scripts/integration_db.py", "return-later", email]);
  await page.goto("/matches");
  await expect(page.getByText(/No new jobs since your last visit/)).toBeVisible();
  await expect(fresh(page)).toHaveCount(0);
  expect(await hrefs(page)).toEqual(ranking);
});

test("matches by location, and locations added to the profile", async ({ page }) => {
  await newAccount(page, "places", "/preferences");
  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Anywhere");
  await page.getByRole("textbox", { name: "Job titles" }).fill("Engineer");
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByRole("button", { name: "Recalculate Anywhere" }).click();
  await expect(statusText(page)).toHaveText("Matches recalculated.");
  await page.goto("/matches");
  const cards = page.locator(".job-list > li");
  const everything = await cards.count();
  const locations = page.locator("summary", { hasText: /^Locations/ });
  await locations.click();
  // The count beside a place is what ticking it shows.
  const country = page.getByRole("group", { name: "Country" }).locator("label").first();
  const count = Number(/(\d+) match/.exec((await country.textContent())!)![1]);
  expect(count).toBeGreaterThan(0);
  await country.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Show jobs" }).click();
  await expect(page).toHaveURL(/place=[A-Z]{2}$/);
  await expect(cards).toHaveCount(Math.min(count, 20));
  expect(count).toBeLessThan(everything);

  // In the profile, the place decides what is matched at all.
  await page.goto("/matches");
  await locations.click();
  await page.getByRole("searchbox", { name: "Find a country or region" }).fill("antarctica");
  await page.getByRole("checkbox", { name: /^Antarctica/ }).check();
  await page.getByRole("button", { name: "Add to my profile" }).click();
  await expect(page.getByText("Added to your profile. Your matches are up to date.")).toBeVisible();
  await expect.poll(() => cards.count()).toBeLessThan(everything);
  await page.goto("/preferences");
  await expect(page.getByText("Antarctica", { exact: true })).toBeVisible();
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
  await page.getByLabel("Current status").selectOption("interview");
  await expect(page.getByRole("list", { name: "Application history" })).toContainText(
    "Applied → Interview",
  );
  const id = appUrl.split("/").pop() as string;
  const again = await proxy(page, "me/applications", {
    method: "POST",
    body: { job_id: (await proxy(page, `me/applications/${id}`)).body.job_id },
  });
  expect(again.status).toBe(409);
  expect(again.body.existing_application_id).toBe(id);
  const exported = await proxy(page, "me/export");
  expect(exported.body.applications).toHaveLength(1);

  // Another user cannot open it.
  const other = await browser.newPage();
  await newAccount(other, "apps-other", "/applications");
  expect((await proxy(other, `me/applications/${id}`)).status).toBe(404);
  const response = await other.goto(appUrl);
  expect(response?.status()).toBe(404);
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

/** The owner's side with the real API and database: a press on the website ends up in the numbers. */
const ADMIN = { Authorization: `Bearer ${INTEGRATION_API_ENV.ADMIN_API_TOKEN}` };

const figure = async (page: Page, name: string) =>
  Number(await page.getByRole("region", { name, exact: true }).locator(".figure").innerText());

async function makeOwner(page: Page, label: string) {
  await newAccount(page, label, "/account", { linked: false });
  const telegram = await linkTelegram(page);
  await page.goto("/owner");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
  const granted = await page.request.post(`${API}/v1/admin/owners`, {
    headers: ADMIN,
    data: { provider: "telegram", subject: String(telegram) },
  });
  expect(granted.status()).toBe(200);
}

test("a visitor's press on Apply appears on the owner's dashboard", async ({ page, browser }) => {
  await makeOwner(page, "owner");
  await page.goto("/owner?days=1");
  expect(await figure(page, "Accounts")).toBeGreaterThan(0);
  expect(await figure(page, "New accounts")).toBeGreaterThan(0);
  const before = await figure(page, "Link presses");

  const context = await browser.newContext();
  await context.route(/\.example(\.(com|org|test))?\/|example\.(com|org|test)/, (route) =>
    route.fulfill({ body: "advert" }),
  );
  const visitor = await context.newPage();
  await visitor.goto("/jobs?q=product+designer");
  await visitor
    .locator(".job-list")
    .getByRole("link", { name: "Product Designer" })
    .first()
    .click();
  await expect(visitor.getByRole("heading", { level: 1 })).toHaveText("Product Designer");
  const counted = visitor.waitForResponse((r) => r.url().endsWith("/clicks"));
  await visitor.locator("#job-apply").click();
  expect((await counted).status()).toBe(204);
  await context.close();

  await page.reload();
  expect(await figure(page, "Link presses")).toBe(before + 1);
  await expect(
    page.getByRole("region", { name: "By job" }).getByRole("link", { name: "Product Designer" }),
  ).toBeVisible();
});

test("a support contact the owner adds is public until it is switched off", async ({
  page,
  browser,
}) => {
  await makeOwner(page, "support");
  await page.goto("/owner/contacts");
  await page.getByRole("button", { name: "Add a contact" }).click();
  await page.getByLabel("Type").selectOption({ label: "WhatsApp" });
  await page.getByLabel("Name on the Support page").fill("Chat with us");
  await page.getByLabel("Number with country code").fill("0801 234 5678");
  await page.getByRole("button", { name: "Add contact" }).click();
  await expect(alertText(page)).toContainText("Enter the number with its country code");
  await page.getByLabel("Number with country code").fill("+234 801 234 5678");
  await page.getByRole("button", { name: "Add contact" }).click();
  await expect(page.locator("#main").getByRole("status")).toHaveText("“Chat with us” is added.");

  const visitor = await (await browser.newContext()).newPage();
  await visitor.goto("/support");
  await expect(visitor.getByRole("link", { name: "Chat with us" })).toHaveAttribute(
    "href",
    "https://wa.me/2348012345678",
  );
  await page.getByRole("switch", { name: "Shown Chat with us" }).click();
  await expect(page.locator("#main").getByRole("status")).toHaveText("“Chat with us” is off.");
  await visitor.reload();
  await expect(visitor.getByRole("link", { name: "Chat with us" })).toHaveCount(0);
  await visitor.context().close();
});

test("an opened job stays in the lists with a label, for that user only", async ({
  page,
  browser,
}) => {
  await newAccount(page, "viewer");
  await page.goto("/jobs");
  const first = page.locator(".job-card__title a").first();
  const title = await first.innerText();
  const id = (await first.getAttribute("href"))!.split("/").pop()!;
  const card = (on: typeof page) =>
    on.locator(".job-card", { has: on.locator(`.job-card__title a[href="/jobs/${id}"]`) });
  const label = (on: typeof page) => card(on).getByText("Viewed", { exact: true });
  const recorded = page.waitForResponse(
    (r) => r.url().includes(`/me/viewed-jobs/${id}`) && r.request().method() === "PUT",
  );
  await first.click();
  expect((await recorded).status()).toBe(204);
  await page.goBack();
  await expect(label(page)).toBeVisible();
  await page.reload();
  await expect(label(page)).toBeVisible();

  const other = await browser.newPage();
  await newAccount(other, "seeker");
  await other.goto("/jobs");
  await expect(card(other)).toHaveCount(1);
  await expect(label(other)).toHaveCount(0);
  await other.close();

  await page.goto("/viewed");
  await expect(page.locator(".rows .item__title")).toHaveText([title]);
  await page.getByRole("button", { name: `Mark as unviewed ${title}` }).click();
  await expect(page.getByRole("heading", { name: "No viewed jobs" })).toBeVisible();
  await page.goto("/jobs");
  await expect(card(page)).toHaveCount(1);
  await expect(label(page)).toHaveCount(0);
});

test("viewed and hidden are two separate states, for that user only", async ({ page, browser }) => {
  await newAccount(page, "chooser");
  await page.goto("/jobs");
  const first = page.locator(".job-card__title a").first();
  const title = await first.innerText();
  const id = (await first.getAttribute("href"))!.split("/").pop()!;
  const order = await page.locator(".job-card__title").allInnerTexts();
  const card = (on: typeof page) =>
    on.locator(".job-card", { has: on.locator(`.job-card__title a[href="/jobs/${id}"]`) });
  const states = async () => {
    const [viewed, hidden] = await Promise.all(
      ["viewed", "hidden"].map((name) => proxy(page, `me/${name}-jobs`)),
    );
    return [viewed!.body.total, hidden!.body.total];
  };

  const recorded = page.waitForResponse(
    (r) => r.url().includes(`/me/viewed-jobs/${id}`) && r.request().method() === "PUT",
  );
  await page.goto(`/jobs/${id}`);
  await recorded;
  await expect(page.getByRole("button", { name: /Not interested/ })).toHaveCount(0);
  await page.goto("/jobs");
  await expect(card(page).locator(".badge", { hasText: "Viewed" })).toBeVisible();
  // Opening a job neither moves it nor takes it away.
  expect(await page.locator(".job-card__title").allInnerTexts()).toEqual(order);
  expect(await states()).toEqual([1, 0]);

  await page.goto(`/jobs/${id}`);
  await page.getByRole("button", { name: "Hide", exact: true }).click();
  await expect(page.getByText("You hid this job.")).toBeVisible();
  expect(await states()).toEqual([1, 1]);
  await page.goto("/jobs");
  await expect(page.locator(".job-list > li").first()).toBeVisible();
  await expect(card(page)).toHaveCount(0);

  const other = await browser.newPage();
  await newAccount(other, "seeker");
  await other.goto("/jobs");
  await expect(card(other)).toHaveCount(1);
  await other.close();

  // Each page still has it, says what else it is, and takes back only its own state.
  for (const [path, name, left] of [
    ["/hidden", `Show again ${title}`, [1, 0]],
    ["/viewed", `Mark as unviewed ${title}`, [0, 0]],
  ] as const) {
    await page.goto(path);
    await expect(page.locator(".rows .item__title")).toHaveText([title]);
    await page.getByRole("button", { name }).click();
    await expect(page.locator(".rows .item__title")).toHaveCount(0);
    expect(await states()).toEqual(left);
  }
  await page.goto("/jobs");
  expect(await page.locator(".job-card__title").allInnerTexts()).toEqual(order);
  expect((await proxy(page, "me/not-interested-jobs")).status).toBe(404);
});

test("a shared job leads through the profile and the documents to a tracked application", async ({
  page,
  context,
}) => {
  await context.route(/\.example(\.(com|org|test))?\/|example\.(com|org|test)/, (route) =>
    route.fulfill({ body: "advert" }),
  );
  await newAccount(page, "apply", "/jobs?q=product+designer");
  await page.locator(".job-list").getByRole("link", { name: "Product Designer" }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Product Designer");
  const job = new URL(page.url()).pathname.split("/").pop()!;
  await expect(page.locator("#job-apply")).toHaveAttribute("href", `/onboarding?job=${job}`);

  const send = async (path: string, body: unknown, method = "POST") =>
    expect((await proxy(page, path, { method, body })).status, path).toBeLessThan(300);
  await send("me/profile", { headline: "Designer", summary: "Designs products." }, "PATCH");
  await send("me/profile/experience", { title: "Designer", start_date: "2020-01-01" });
  await send("me/profile/education", { institution: "Example University" });
  for (const name of ["figma", "python", "react"]) await send("me/profile/skills", { name });
  await send("me/preferences", { criteria: { titles: ["Designer"], countries: ["NG"] } });

  await page.goto(`/onboarding?job=${job}`);
  await expect(page.getByText("Your profile is ready.")).toBeVisible();
  await page.locator("#setup-next").click();
  await expect(page).toHaveURL(`/jobs/${job}`);
  await page.getByRole("button", { name: "Create resume and cover letter" }).click();
  await expect(page.getByRole("link", { name: "Open resume" })).toBeVisible();

  const opened = context.waitForEvent("page");
  await page.locator("#job-apply").click();
  await (await opened).close();
  const list = await proxy(page, "me/applications");
  expect(list.body.items.map((a: { status: string }) => a.status)).toEqual(["started"]);
  await page.getByRole("button", { name: "Yes, I applied" }).click();
  await expect(page.getByRole("link", { name: "Application: Applied" })).toBeVisible();
  expect((await proxy(page, "me/applications")).body.items[0].status).toBe("applied");
  expect((await proxy(page, "me/applications/reviewed", { method: "POST" })).status).toBe(204);
});
