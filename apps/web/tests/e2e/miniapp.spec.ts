import { expect, test, type Page } from "@playwright/test";

import { alert, expectAccessible, jobId, mock, signIn } from "./helpers";

/**
 * The real telegram-web-app.js is blocked; a stub WebApp object provides
 * initData. The mock API stands in for the backend's HMAC check (that check is
 * covered by the API's own tests); here we verify the browser sends the raw
 * initData string only and handles every outcome.
 */
async function openInTelegram(page: Page, initData: string, startParam?: string) {
  await page.route("https://telegram.org/**", (route) => route.abort());
  await page.addInitScript(
    ([raw, start]) => {
      const calls: string[] = [];
      (window as unknown as { __tg: string[] }).__tg = calls;
      (window as unknown as { Telegram: unknown }).Telegram = {
        WebApp: {
          initData: raw,
          initDataUnsafe: { user: { id: 999999 }, start_param: start ?? undefined },
          colorScheme: "dark",
          themeParams: { bg_color: "#17212b", text_color: "#f5f5f5", button_color: "#5288c1" },
          ready: () => calls.push("ready"),
          expand: () => calls.push("expand"),
          close: () => calls.push("close"),
          onEvent: () => {},
          BackButton: {
            show: () => calls.push("back:show"),
            hide: () => calls.push("back:hide"),
            onClick: () => {},
            offClick: () => {},
          },
        },
      };
    },
    [initData, startParam ?? null] as const,
  );
  await page.goto("/miniapp");
}

test.beforeEach(() => mock("reset"));

test("linked Telegram user is signed in and routed by the start parameter @mobile", async ({
  page,
  context,
}) => {
  const raw =
    "query_id=AAA&user=%7B%22id%22%3A42%7D&auth_date=1766134800&signed=linked&hash=" +
    "a".repeat(64);
  await openInTelegram(page, raw, "saved");
  await page.waitForURL("**/saved");
  await expect(page.getByRole("heading", { name: "Saved jobs", exact: true })).toBeVisible();
  expect((await mock("last-init-data")).init_data).toBe(raw);
  const cookie = (await context.cookies()).find((c) => c.name === "screed_session");
  expect(cookie).toMatchObject({ httpOnly: true, secure: true, sameSite: "None" });
  expect(await page.evaluate(() => document.documentElement.dataset.miniapp)).toBe("true");
  expect(await page.evaluate(() => (window as unknown as { __tg: string[] }).__tg)).toContain(
    "ready",
  );
  const background = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--tg-bg").trim(),
  );
  expect(background).toBe("#17212b");
});

test("if the API cannot set up the Telegram account, nothing is signed in", async ({
  page,
  context,
}) => {
  await openInTelegram(page, "auth_date=1766134800&signed=unlinked&hash=" + "b".repeat(64));
  await expect(page.getByText(/could not set up your account from Telegram/)).toBeVisible();
  await expect(page.getByRole("link", { name: /register|create account/i })).toHaveCount(0);
  expect((await context.cookies()).find((c) => c.name === "screed_session")).toBeUndefined();
  await expectAccessible(page);
});

test("invalid or expired init data shows an error with retry", async ({ page, context }) => {
  await openInTelegram(page, "auth_date=1&hash=" + "c".repeat(64));
  await expect(alert(page)).toContainText(/reopen/i);
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  expect((await context.cookies()).find((c) => c.name === "screed_session")).toBeUndefined();
});

test("the browser never sends initDataUnsafe or a separate Telegram user id", async ({ page }) => {
  const bodies: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/auth/telegram")) bodies.push(request.postData() ?? "");
  });
  const raw = "auth_date=1766134800&signed=linked&hash=" + "d".repeat(64);
  await openInTelegram(page, raw);
  await page.waitForURL("**/dashboard");
  expect(bodies).toEqual([JSON.stringify({ init_data: raw })]);
});

test("outside Telegram the Mini App page falls back to the website @mobile", async ({ page }) => {
  await page.route("https://telegram.org/**", (route) => route.abort());
  await page.goto("/miniapp");
  await expect(page.getByText(/Open it from the SCREED bot in Telegram/)).toBeVisible({
    timeout: 10_000,
  });
  await expect(page.getByRole("link", { name: "find jobs", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.dataset.miniapp)).toBeUndefined();
});

test("the normal website loads no Telegram code", async ({ page }) => {
  const telegram: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("telegram.org")) telegram.push(request.url());
  });
  await page.goto("/jobs");
  await page.goto("/");
  expect(telegram).toEqual([]);
});

test("Mini App shell: tab bar and the More hub @mobile", async ({ page }) => {
  const raw =
    "query_id=AAA&user=%7B%22id%22%3A42%7D&auth_date=1766134800&signed=linked&hash=" +
    "a".repeat(64);
  await openInTelegram(page, raw, "home");
  await page.waitForURL("**/dashboard");
  const tabs = page.getByRole("navigation", { name: "SCREED" });
  await expect(tabs).toBeVisible();
  await expect(page.locator(".site-header")).toBeHidden();
  await tabs.getByRole("link", { name: "More" }).click();
  await page.waitForURL("**/more");
  for (const area of ["Discover", "Career", "Settings"]) {
    await expect(page.getByRole("heading", { name: area })).toBeVisible();
  }
  await expect(tabs.getByRole("link", { name: "More" })).toHaveAttribute("aria-current", "page");
  await page.getByRole("link", { name: /Interview prep/ }).click();
  await page.waitForURL("**/prep");
  await expectAccessible(page);
});

/** Telegram's script arrives after the page, as it does for real, and records every call. */
async function lateTelegram(page: Pick<Page, "route" | "addInitScript">) {
  await page.route("https://telegram.org/**", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: `
        const calls = (window.__tg = []);
        const button = (name) => {
          const handlers = new Set();
          return {
            show: () => calls.push(name + ":show"),
            hide: () => calls.push(name + ":hide"),
            onClick: (h) => handlers.add(h),
            offClick: (h) => handlers.delete(h),
            press: () => handlers.forEach((h) => h()),
            setParams: (p) => { window.__main = { ...window.__main, ...p }; },
          };
        };
        window.Telegram = { WebApp: {
          initData: "signed", colorScheme: "light",
          themeParams: { bg_color: "#ffffff", secondary_bg_color: "#efeff4", section_bg_color: "#ffffff" },
          ready() {}, expand() {}, onEvent() {},
          openLink: (url) => calls.push("open:" + url),
          BackButton: button("back"), SettingsButton: button("settings"), MainButton: button("main"),
        } };`,
    }),
  );
  await page.addInitScript(() => sessionStorage.setItem("screed:miniapp", "1"));
}

type Stub = {
  __tg: string[];
  __main?: { text?: string; is_visible?: boolean };
  Telegram: { WebApp: Record<"MainButton" | "BackButton" | "SettingsButton", { press(): void }> };
};

for (const [name, older] of [
  ["", false],
  [", on a phone without the Navigation API", true],
] as const) {
  test(`Mini App: Back still works on the page the bot opened${name} @mobile`, async ({
    page,
    context,
  }) => {
    if (older) {
      await context.addInitScript(() =>
        Object.defineProperty(window, "navigation", { value: undefined }),
      );
    }
    await signIn(page);
    await lateTelegram(context);
    // A bot message opens the job in a new window, with nothing behind it.
    const opened = context.waitForEvent("page");
    await page.evaluate((url) => void window.open(url, "_blank", "noopener"), `/jobs/${jobId(1)}`);
    const app = await opened;
    await expect(app.locator("html")).toHaveAttribute("data-miniapp", "true");
    expect(await app.evaluate(() => window.history.length)).toBe(1);
    const back = () =>
      app.evaluate(() => (window as unknown as Stub).Telegram.WebApp.BackButton.press());

    await app.getByRole("link", { name: "Example Payments Ltd" }).first().click();
    await app.waitForURL("**/companies/**");
    await expect(app.getByRole("heading", { level: 1 })).toHaveText("Example Payments Ltd");
    await back();
    await app.waitForURL(`**/jobs/${jobId(1)}`);
    await expect(app.locator("#job-apply")).toBeAttached();
    await back();
    await app.waitForURL("**/matches");
  });
}

test("Mini App: Telegram's own buttons drive the page @mobile", async ({ page }) => {
  await signIn(page);
  await lateTelegram(page);
  await page.goto(`/jobs/${jobId(1)}`);
  const calls = () => page.evaluate(() => (window as unknown as Stub).__tg);
  const main = () => page.evaluate(() => (window as unknown as Stub).__main);

  // The main action moves to Telegram's button; the page keeps the rest.
  await expect.poll(main).toEqual({
    text: "Apply on the original posting",
    is_active: true,
    is_visible: true,
  });
  await expect(page.locator("#job-apply")).toBeHidden();
  await expect(page.getByRole("navigation", { name: "SCREED" })).toBeHidden();
  await expect(page.getByRole("button", { name: "Save job" })).toBeVisible();
  const href = await page.locator("#job-apply").getAttribute("href");
  await page.evaluate(() => (window as unknown as Stub).Telegram.WebApp.MainButton.press());
  expect(await calls()).toContain(`open:${href}`);

  // Back works on the first page too, although Telegram's script came late.
  expect(await calls()).toContain("back:show");
  await expect(page.locator("html")).toHaveAttribute("data-tg-grouped", "true");
  await expectAccessible(page);

  await page.evaluate(() => (window as unknown as Stub).Telegram.WebApp.SettingsButton.press());
  await page.waitForURL("**/account");
  await expect.poll(async () => (await main())?.is_visible).toBe(false);
  await expect(page.getByRole("navigation", { name: "SCREED" })).toBeVisible();
  await page.evaluate(() => (window as unknown as Stub).Telegram.WebApp.BackButton.press());
  await page.waitForURL(`**/jobs/${jobId(1)}`);
});

for (const [param, path] of [
  ["calendar", "/applications/calendar"],
  ["capture", "/applications/new"],
  ["offers", "/applications/offers"],
] as const)
  test(`the bot's ${param} link opens its page signed in @mobile`, async ({ page }) => {
    const raw =
      "query_id=AAA&user=%7B%22id%22%3A42%7D&auth_date=1766134800&signed=linked&hash=" +
      "a".repeat(64);
    await openInTelegram(page, raw, param);
    await page.waitForURL(`**${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expectAccessible(page);
  });
