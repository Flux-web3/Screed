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

/** One call as the page's own code makes it. */
function call<T>(page: Page, path: string, method = "GET", body?: unknown): Promise<T> {
  return page.evaluate(
    async ([path, method, body]) => {
      const response = await fetch(`/api/proxy/${path}`, {
        method,
        headers: { "Content-Type": "application/json", "x-screed-csrf": "1" },
        body: body ? JSON.stringify(body) : undefined,
      });
      if (!response.ok) throw new Error(`${path}: ${response.status}`);
      return response.status === 204 ? null : response.json();
    },
    [path, method, body] as const,
  ) as Promise<T>;
}

/** Sections of an application are folded on a phone and when they are empty. */
async function section(page: Page, name: string) {
  const region = page.getByRole("region", { name, exact: true });
  const fold = page.locator("details:not([open]) > summary").filter({ hasText: name }).first();
  if (!(await region.isVisible()) && (await fold.count())) await fold.click();
  await expect(region).toBeVisible();
  return region;
}

test("journey A: from the bot's first message to the first match", async ({ page }) => {
  const user = new TelegramUser(page);
  const welcome = await user.say("/start");
  const opens = welcome.reply_markup!.inline_keyboard.flat().find((one) => one.web_app)!;
  await insideTelegram(page, user.id);
  const url = new URL(opens.web_app!.url);
  await page.goto(url.pathname + url.search);
  await page.waitForURL((now) => !now.pathname.startsWith("/miniapp"));
  expect(await signedInAs(page)).toBe(200);

  await page.goto("/preferences");
  await page.getByRole("button", { name: "New preference profile" }).click();
  await page.getByLabel("Profile name").fill("Platform roles");
  await page.getByLabel("Job titles").fill("Platform Engineer");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Profile created.")).toBeVisible();
  await page.goto("/matches");
  await page.getByRole("button", { name: "Recalculate matches" }).click();
  await expect(page.locator(".job-list > li").first()).toContainText("Platform Engineer");
  expect((await user.say("/recommendations")).text).toContain("Platform Engineer");
});

test("journeys B and F: a visitor's search leads to a saved job, there on the next visit", async ({
  page,
  browser,
}) => {
  const user = new TelegramUser(page);
  await page.goto("/jobs?q=product+designer");
  await page.locator(".job-list").getByRole("link", { name: "Product Designer" }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Product Designer");
  const job = new URL(page.url()).pathname;
  const signIn = await page.getByRole("link", { name: /Sign in to save/ }).getAttribute("href");
  expect(new URL(signIn!, page.url()).searchParams.get("next")).toBe(job);
  await user.press(button(await startLogin(page, user, job), /Approve/));
  await page.waitForURL(`**${job}`, { timeout: 30_000 });
  await page.getByRole("button", { name: "Save job" }).click();
  await expect(page.getByRole("button", { name: "Saved ✓" })).toBeVisible();
  const { application_id: id } = await call<{ application_id: string }>(
    page,
    "me/applications/start",
    "POST",
    { job_id: job.split("/").pop() },
  );
  await call(page, `me/applications/${id}`, "PATCH", {
    next_follow_up_at: new Date(Date.now() - 2 * 86_400_000).toISOString(),
    follow_up_note: "Send the portfolio",
  });

  // The next visit, on the phone.
  const phone = await browser.newPage();
  await insideTelegram(phone, user.id);
  await phone.goto("/miniapp?start=dashboard");
  await phone.waitForURL("**/dashboard");
  await expect(phone.locator("#main")).toContainText("Follow up with Sample Health Co");
  await phone.goto("/saved?q=designer&offered=true");
  await expect(phone.locator(".job-list > li")).toHaveCount(1);
  await phone.goto("/saved?offered=false");
  await expect(
    phone.getByRole("heading", { name: "No saved jobs match these filters" }),
  ).toBeVisible();
  await phone.goto("/applications/follow-ups");
  await expect(phone.locator("#main")).toContainText("Overdue");
  await expect(phone.locator("#main")).toContainText("Product Designer");
  await phone.close();
});

test("journeys D and E: preparing, applying, interview, offer, decision and archive", async ({
  page,
}) => {
  const user = new TelegramUser(page);
  await insideTelegram(page, user.id);
  await page.goto("/miniapp?start=applications");
  await page.waitForURL("**/applications");
  const jobs = await call<{ items: { id: string; title: string }[] }>(
    page,
    "jobs?q=product+designer",
  );
  const job = jobs.items[0]!;
  const { application_id: id } = await call<{ application_id: string }>(
    page,
    "me/applications/start",
    "POST",
    { job_id: job.id },
  );
  await page.goto(`/applications/${id}`);
  const status = page.getByLabel("Current status");
  await expect(status).toHaveValue("started");
  for (const stage of ["applied", "screening"]) {
    await status.selectOption(stage);
    await expect(page.locator(`.stage-track [data-stage="${stage}"]`)).toHaveAttribute(
      "aria-current",
      "step",
    );
  }
  const interviews = await section(page, "Interviews");
  await interviews.getByText("Schedule an interview").click();
  const day = new Date(Date.now() + 5 * 86_400_000).toISOString().slice(0, 10);
  await interviews.locator('input[type="datetime-local"]').fill(`${day}T10:00`);
  await interviews.getByRole("button", { name: "Add interview" }).click();
  await expect(status).toHaveValue("interview");
  expect((await user.say("/interviews")).text).toContain(job.title);

  await page.goto(`/jobs/${job.id}`);
  await page.waitForLoadState("networkidle");
  await page.getByRole("button", { name: "Prepare for interview" }).click();
  await expect(page).toHaveURL(/\/prep\/[0-9a-f-]{36}$/);

  await page.goto(`/applications/${id}`);
  await status.selectOption("offer");
  await expect(page.locator('.stage-track [data-stage="offer"]')).toHaveAttribute(
    "aria-current",
    "step",
  );
  const offer = await section(page, "Offer");
  await offer.getByText("Write down an offer").click();
  await offer.getByLabel("Pay offered").fill("450000");
  await offer.getByLabel("Currency").fill("NGN");
  await offer.getByRole("button", { name: "Save offer" }).click();
  await expect(offer).toContainText("NGN 450,000 a month");
  await offer.getByText("Change the offer or your decision").click();
  await offer.getByLabel("Your decision").selectOption("accepted");
  await offer.getByRole("button", { name: "Save offer" }).click();
  await expect(offer).toContainText("accepted, on");
  await page.getByRole("button", { name: "Archive application" }).click();
  await expect(page.getByText("It is off your board")).toBeVisible();
  await page.goto("/applications");
  await expect(page.getByRole("link", { name: "1 more in the archive" })).toBeVisible();

  // Everything that was written down is the user's to take away.
  const exported = JSON.stringify(await call(page, "me/export"));
  for (const part of ["450000", "accepted", "screening", job.title])
    expect(exported).toContain(part);
});
