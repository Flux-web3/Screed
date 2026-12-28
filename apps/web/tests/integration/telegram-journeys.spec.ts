import { execFileSync } from "node:child_process";

import { expect, test, type Page } from "@playwright/test";

import { INTEGRATION_API_ENV } from "../../playwright.integration.config";
import { button, insideTelegram, TelegramUser } from "./telegram-user";

/** Whole journeys through the real website, API, bot and database. Only Telegram itself is a stand-in. */

const signedInAs = (page: Page) =>
  page.evaluate(async () => {
    const response = await fetch("/api/proxy/me", { headers: { "x-screed-csrf": "1" } });
    return response.status;
  });

/** "Continue with Telegram": returns the bot's question, asked after the deep link was opened. */
async function startLogin(page: Page, user: TelegramUser, next: string) {
  await page.context().route("https://t.me/**", (route) => route.fulfill({ body: "Telegram" }));
  await page.goto(`/login?next=${encodeURIComponent(next)}`);
  const started = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/auth/telegram-login") && r.request().postData()!.includes("start"),
  );
  await page.getByRole("button", { name: "Continue with Telegram" }).click();
  const { deep_link, confirm_word } = await (await started).json();
  const question = await user.say(`/start ${new URL(deep_link).searchParams.get("start")}`);
  expect(question.text).toContain(confirm_word);
  await expect(page.getByText(confirm_word)).toBeVisible();
  return question;
}

test("an approval given while the connection was down still signs the browser in", async ({
  page,
  context,
}) => {
  const user = new TelegramUser(page);
  const question = await startLogin(page, user, "/saved");
  let lost = 0;
  await page.route("**/api/auth/telegram-login", (route) => {
    lost += 1;
    return route.abort("internetdisconnected");
  });
  await expect.poll(() => lost, { timeout: 15_000 }).toBeGreaterThan(1);
  expect((await user.press(button(question, /Approve/))).text).toContain("Approved");
  expect((await context.cookies()).some((c) => c.name === "screed_session")).toBe(false);
  await page.unroute("**/api/auth/telegram-login");
  await page.waitForURL("**/saved", { timeout: 30_000 });
  expect(await signedInAs(page)).toBe(200);
});

test("a page reloaded during sign-in, before and after the approval, still signs in", async ({
  page,
}) => {
  const user = new TelegramUser(page);
  const question = await startLogin(page, user, "/saved");
  await page.reload();
  await expect(page.getByRole("button", { name: "Continue with Telegram" })).toBeHidden();
  // The phone drops the page while the user is in Telegram, and loads it again afterwards.
  const address = page.url();
  await page.goto("about:blank");
  await user.press(button(question, /Approve/));
  await page.goto(address);
  await page.waitForURL("**/saved", { timeout: 30_000 });
  expect(await signedInAs(page)).toBe(200);
});

test("a session that ended inside Telegram is renewed on the same page", async ({ page }) => {
  const user = new TelegramUser(page);
  await insideTelegram(page, user.id);
  await page.goto("/miniapp?start=saved");
  await page.waitForURL("**/saved");
  const cookie = async () =>
    (await page.context().cookies()).find((c) => c.name === "screed_session")?.value;
  const before = await cookie();
  const expired = execFileSync(
    process.env.SCREED_PYTHON ?? "python",
    ["scripts/integration_db.py", "expire-sessions", String(user.id)],
    { cwd: "../api", env: { ...process.env, ...INTEGRATION_API_ENV }, encoding: "utf8" },
  );
  expect(expired).toContain("expired 1 session(s)");
  const filtered = "/applications?view=list&status=interview&q=Example+%26+Co";
  await page.goto(filtered);
  await page.waitForURL((url) => url.pathname + url.search === filtered);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Applications");
  expect(await signedInAs(page)).toBe(200);
  expect(await cookie()).not.toBe(before);
});

test("sign out on all devices ends every session of that account only", async ({
  page,
  browser,
}) => {
  const user = new TelegramUser(page);
  const open = async (target: Page, id: number) => {
    await insideTelegram(target, id);
    await target.goto("/miniapp?start=saved");
    await target.waitForURL("**/saved");
  };
  const phone = await browser.newPage();
  const stranger = await browser.newPage();
  await open(phone, user.id);
  await open(stranger, new TelegramUser(stranger).id);
  // The website, signed in to the same account.
  const question = await startLogin(page, user, "/account");
  await user.press(button(question, /Approve/));
  await page.waitForURL("**/account", { timeout: 30_000 });

  await page.getByRole("button", { name: "Sign out on all devices" }).click();
  await page.waitForURL((url) => url.pathname !== "/account");
  expect((await page.context().cookies()).some((c) => c.name === "screed_session")).toBe(false);
  expect(await signedInAs(phone)).toBe(401);
  expect(await signedInAs(stranger)).toBe(200);
  await phone.close();
  await stranger.close();
});

for (const [command, path, heading] of [
  ["/applications", "/applications", "Applications"],
  ["/interviews", "/applications/interviews", "Interviews"],
  ["/followups", "/applications/follow-ups", "Follow-ups"],
  ["/profile", "/profile", "Your profile"],
] as const)
  test(`the bot's ${command} button opens the page, signed in`, async ({ page }) => {
    const user = new TelegramUser(page);
    const answer = await user.say(command);
    const url = new URL(answer.reply_markup!.inline_keyboard[0]![0]!.web_app!.url);
    expect(url.origin).toBe(INTEGRATION_API_ENV.PUBLIC_WEB_URL);
    await insideTelegram(page, user.id);
    await page.goto(url.pathname + url.search);
    await page.waitForURL((now) => now.pathname === path);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(heading);
    expect(await signedInAs(page)).toBe(200);
  });

test("the bot and its two pages show the same interviews and follow-ups", async ({ page }) => {
  const user = new TelegramUser(page);
  await insideTelegram(page, user.id);
  await page.goto("/miniapp?start=applications");
  await page.waitForURL("**/applications");
  const send = (path: string, body: unknown) =>
    page.evaluate(
      async ([path, body]) => {
        const response = await fetch(`/api/proxy/${path}`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "x-screed-csrf": "1" },
          body: JSON.stringify(body),
        });
        if (!response.ok) throw new Error(`${path}: ${response.status}`);
        return response.json();
      },
      [path, body] as const,
    );
  const inDays = (days: number) => new Date(Date.now() + days * 86_400_000).toISOString();
  const app = await send("me/applications", {
    company_name: "Example Works",
    job_title: "Data Analyst",
    next_follow_up_at: inDays(2),
    follow_up_note: "Ask about the start date",
  });
  // Beyond the 30 days that the overview looks ahead.
  await send(`me/applications/${app.id}/interviews`, { scheduled_at: inDays(45), kind: "video" });
  for (const [command, items] of [
    ["/interviews", "Interviews to come"],
    ["/followups", "Next 7 days"],
  ] as const) {
    const answer = await user.say(command);
    expect(answer.text).toContain("Data Analyst");
    const url = new URL(answer.reply_markup!.inline_keyboard[0]![0]!.web_app!.url);
    await page.goto(url.pathname + url.search);
    const list =
      command === "/interviews"
        ? page.getByRole("list", { name: items })
        : page.getByRole("region", { name: items }).getByRole("list");
    await expect(list.getByRole("listitem")).toHaveCount(1);
    await list.getByRole("link", { name: "Data Analyst, Example Works" }).click();
    await page.waitForURL(`**/applications/${app.id}`);
  }
});

test("a follow-up of an application that is still to be sent is in the bot and on the page", async ({
  page,
}) => {
  const user = new TelegramUser(page);
  await insideTelegram(page, user.id);
  await page.goto("/miniapp?start=applications");
  await page.waitForURL("**/applications");
  const title = await page.evaluate(
    async (at) => {
      const call = async (path: string, method = "GET", body?: unknown) => {
        const response = await fetch(`/api/proxy/${path}`, {
          method,
          headers: { "Content-Type": "application/json", "x-screed-csrf": "1" },
          body: body ? JSON.stringify(body) : undefined,
        });
        if (!response.ok) throw new Error(`${path}: ${response.status}`);
        return response.json();
      };
      const job = (await call("jobs?limit=1")).items[0];
      const { application_id, status } = await call("me/applications/start", "POST", {
        job_id: job.id,
      });
      if (status !== "started") throw new Error(status);
      await call(`me/applications/${application_id}`, "PATCH", { next_follow_up_at: at });
      return job.title as string;
    },
    new Date(Date.now() + 2 * 86_400_000).toISOString(),
  );
  const answer = await user.say("/followups");
  expect(answer.text).toContain(title);
  const url = new URL(answer.reply_markup!.inline_keyboard[0]![0]!.web_app!.url);
  await page.goto(url.pathname + url.search);
  const item = page.getByRole("region", { name: "Next 7 days" }).getByRole("listitem");
  await expect(item).toContainText(title);
  await expect(item).toContainText("To apply");
});
