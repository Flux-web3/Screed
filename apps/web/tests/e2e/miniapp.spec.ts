import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import { alert, buildSearch, expectAccessible, jobId, mock, signIn } from "./helpers";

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

const LINKED =
  "query_id=AAA&user=%7B%22id%22%3A42%7D&auth_date=1766134800&signed=linked&hash=" + "a".repeat(64);
const sessions = async (context: BrowserContext) =>
  (await context.cookies()).filter((c) => c.name === "screed_session");

test("jobs can be hidden and brought back inside the Mini App @mobile", async ({ page }) => {
  await openInTelegram(page, LINKED, "jobs");
  await page.waitForURL((url) => url.pathname !== "/miniapp");
  await page.goto("/jobs");
  const cards = page.locator(".job-list > li");
  await expect(cards).toHaveCount(20);
  const title = await page.locator(".job-card__title").first().innerText();
  const button = page.getByRole("button", { name: `Hide ${title}`, exact: true });
  await button.click();
  await expect(button).toHaveCount(0);
  await expect(cards).toHaveCount(20);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(button).toBeVisible();
  await button.click();
  await expect(button).toHaveCount(0);
  await page.goto("/hidden");
  await expect(page.locator("#main .rows > li")).toContainText(title);
});

test("signing out of the Mini App removes its cookie and ends the session @mobile", async ({
  page,
  context,
}) => {
  await openInTelegram(page, LINKED, "dashboard");
  await page.waitForURL("**/dashboard");
  expect(await sessions(context)).toHaveLength(1);
  await page.goto("/more");
  await page.getByRole("button", { name: "Sign out", exact: true }).last().click();
  await page.waitForURL((url) => url.pathname === "/");
  expect(await sessions(context)).toEqual([]);
  expect(await mock("tokens")).toEqual([]);
  await page.goto("/saved");
  await page.waitForURL("**/login?next=%2Fsaved");
});

test("a website session and a Mini App session never coexist, and sign-out ends both", async ({
  page,
  context,
}) => {
  await signIn(page, "ada@example.com", "/dashboard");
  const [website] = await sessions(context);
  await openInTelegram(page, LINKED, "dashboard");
  await page.waitForURL("**/dashboard");
  const [miniApp, ...others] = await sessions(context);
  expect(others).toEqual([]);
  expect(miniApp).toMatchObject({ sameSite: "None" });

  // Browsers that already hold both, from before this was fixed.
  await context.addCookies([website!]);
  expect(await sessions(context)).toHaveLength(2);
  expect(await mock("tokens")).toHaveLength(2);
  const status = await page.evaluate(async () => {
    const headers = { "X-Screed-CSRF": "1" };
    return (await fetch("/api/auth/logout", { method: "POST", headers })).status;
  });
  expect(status).toBe(200);
  expect(await sessions(context)).toEqual([]);
  expect(await mock("tokens")).toEqual([]);
});

test("the Mini App builds a search one entry at a time @mobile", async ({ page }) => {
  await openInTelegram(page, LINKED, "jobs");
  await expect(page).toHaveURL(/\/jobs/);
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 700 });
    await buildSearch(page);
  }
});

test("sign-out works inside Telegram Web, where SCREED is a cross-site iframe", async ({
  page,
  context,
}) => {
  // Served here, not by Telegram: SCREED refuses to be framed by any other site.
  // Chromium asks before a public page may frame localhost, which only a test does.
  await context.grantPermissions(["local-network-access"], { origin: "https://web.telegram.org" });
  await page.route("https://web.telegram.org/", (route) =>
    route.fulfill({
      contentType: "text/html",
      body: '<title>Telegram</title><iframe allow="local-network-access" src="http://localhost:3100/jobs"></iframe>',
    }),
  );
  await page.goto("https://web.telegram.org/");
  await expect(page.frameLocator("iframe").getByRole("heading", { level: 1 })).toBeVisible();
  const frame = page.frames().find((f) => f.url().endsWith("/jobs"))!;
  const call = (path: string, body?: unknown) =>
    frame.evaluate(
      async ([url, json]) => {
        const response = await fetch(url, {
          method: json === null ? "GET" : "POST",
          headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
          body: json,
        });
        return response.status;
      },
      [path, body === undefined ? null : JSON.stringify(body)] as const,
    );
  expect(await call("/api/auth/telegram", { init_data: LINKED })).toBe(200);
  expect(await call("/api/proxy/me")).toBe(200);
  expect(await sessions(context)).toMatchObject([{ sameSite: "None", secure: true }]);
  expect(await call("/api/auth/logout", {})).toBe(200);
  expect(await sessions(context)).toEqual([]);
  expect(await call("/api/proxy/me")).toBe(401);
});

test("an expired Mini App session is cleared by the first refused request", async ({
  page,
  context,
}) => {
  await openInTelegram(page, LINKED, "dashboard");
  await page.waitForURL("**/dashboard");
  await mock("revoke-sessions");
  expect(await page.evaluate(async () => (await fetch("/api/proxy/me")).status)).toBe(401);
  expect(await sessions(context)).toEqual([]);
});

test("an ended Mini App session is renewed, on the page it ended on @mobile", async ({ page }) => {
  await openInTelegram(page, LINKED, "dashboard");
  await page.waitForURL("**/dashboard");
  await mock("revoke-sessions");
  await page.goto("/saved");
  await expect(page.getByRole("heading", { name: "Saved jobs", exact: true })).toBeVisible();
  // A client that keeps losing its session is not sent round in circles.
  await mock("revoke-sessions");
  await page.goto("/saved");
  await expect(page.getByRole("button", { name: "Continue with Telegram" })).toBeVisible();
});

test("a Telegram account is not told that its email is missing or not verified", async ({
  page,
}) => {
  await openInTelegram(page, LINKED);
  await page.waitForURL("**/dashboard");
  await page.goto("/account");
  await expect(page.getByText("You sign in with Telegram.")).toBeVisible();
  await expect(page.getByText("Not verified")).toHaveCount(0);
});

test("an account without a password is deleted by typing DELETE @mobile", async ({
  page,
  context,
}) => {
  await openInTelegram(page, LINKED, "dashboard");
  await page.waitForURL("**/dashboard");
  await page.goto("/account");
  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete your account?" });
  await expect(dialog.getByLabel("Password")).toHaveCount(0);
  await expectAccessible(page);

  const confirm = dialog.getByLabel("Type DELETE to confirm");
  await confirm.fill("delete it");
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  expect(await confirm.evaluate((input: HTMLInputElement) => input.validity.valid)).toBe(false);
  expect(await mock("tokens")).toHaveLength(1);

  await confirm.fill("DELETE");
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  await page.waitForURL((url) => url.pathname === "/");
  expect(await sessions(context)).toEqual([]);
  expect(await mock("tokens")).toEqual([]);
});

test("an old sign-in must be renewed before deleting", async ({ page, context }) => {
  await openInTelegram(page, LINKED, "dashboard");
  await page.waitForURL("**/dashboard");
  await mock("sign-in-too-old", { value: true });
  await page.goto("/account");
  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete your account?" });
  await dialog.getByLabel("Type DELETE to confirm").fill("DELETE");
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  await expect(dialog.getByRole("alert")).toContainText("open it again from the bot");
  await expect(dialog.getByRole("button", { name: "Delete permanently" })).toHaveCount(0);
  await expectAccessible(page);
  expect(await sessions(context)).toHaveLength(1);
});

test("an account with no way to sign in is told to reconnect, not signed out", async ({
  page,
  context,
}) => {
  await openInTelegram(page, LINKED, "dashboard");
  await page.waitForURL("**/dashboard");
  await mock("sign-in-too-old", { value: true });
  await mock("link-telegram", { email: "telegram@example.com", linked: false });
  await page.goto("/account");
  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete your account?" });
  await dialog.getByLabel("Type DELETE to confirm").fill("DELETE");
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  // Signing in again would open a new account and strand this one.
  await expect(dialog.getByRole("alert")).toContainText("no way to sign in");
  await expect(dialog.getByRole("button", { name: "Sign in again" })).toHaveCount(0);
  await dialog.getByRole("link", { name: "Connect Telegram" }).click();
  await page.waitForURL("**/telegram");
  expect(await sessions(context)).toHaveLength(1);
});

test("Telegram stays connected when it is the only way to sign in", async ({ page }) => {
  await openInTelegram(page, LINKED, "dashboard");
  await page.waitForURL("**/dashboard");
  await page.goto("/telegram");
  await page.getByRole("button", { name: "Unlink Telegram" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Unlink" }).click();
  await expect(alert(page)).toContainText("only way to sign in");
  await expect(page.getByRole("heading", { name: "Linked" })).toBeVisible();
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
  await mock("finish-profile", { email: "ada@example.com" });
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
  // It is counted like a press on the page, although no link was clicked.
  await expect.poll(async () => (await mock("clicks")).length).toBe(1);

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

test("a page tapped while the connection is lost opens once it returns @mobile", async ({
  page,
  context,
}) => {
  await openInTelegram(page, LINKED);
  await page.waitForURL("**/dashboard");
  await page.waitForLoadState("networkidle");
  const lost = page.getByText("No connection. SCREED will carry on when it returns.");

  await context.setOffline(true);
  await page.getByRole("navigation", { name: "SCREED" }).getByText("Applications").click();
  await expect(lost).toBeVisible();
  // The app is still there; the browser's own error page would have no heading or tabs.
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator(".tabbar a")).toHaveCount(5);
  await expectAccessible(page);

  await context.setOffline(false);
  await page.waitForURL("**/applications");
  await expect(page.getByRole("heading", { name: "Applications", level: 1 })).toBeVisible();
  await expect(lost).toBeHidden();
});

test("sign-in interrupted by a lost connection finishes by itself when it returns", async ({
  page,
}) => {
  await page.route("**/api/auth/telegram", (route) => route.abort("internetdisconnected"));
  await openInTelegram(page, LINKED);
  await expect(alert(page)).toContainText("You appear to be offline");
  await page.unroute("**/api/auth/telegram");
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.waitForURL("**/dashboard");
});

test("Mini App: a document's PDF is sent to the chat on request @mobile", async ({ page }) => {
  await openInTelegram(page, LINKED, "documents");
  await page.waitForURL("**/documents");
  await page.getByRole("button", { name: "New general resume" }).click();
  await expect(page).toHaveURL(/\/documents\/[0-9a-f-]{36}$/);
  const sent = page.waitForResponse((r) => r.url().endsWith("/send"));
  await page.getByRole("button", { name: "Send PDF to my chat" }).click();
  expect((await sent).status()).toBe(204);
  await expect(page.getByRole("status")).toContainText("The PDF is in your chat");
  await expectAccessible(page);
});
