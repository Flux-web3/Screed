import { expect, test, type Page } from "@playwright/test";

import { alert, expectAccessible, mock, signIn } from "./helpers";

/** "Continue with Telegram" on the website: the main way in. The bot is the mock API. */
test.beforeEach(async ({ context }) => {
  await mock("reset");
  await context.route("https://t.me/**", (route) => route.fulfill({ body: "Telegram" }));
});

async function start(page: Page, next = "/saved") {
  await page.goto(`/login?next=${encodeURIComponent(next)}`);
  await page.getByRole("button", { name: "Continue with Telegram" }).click();
  await expect(page.getByText("MANGO")).toBeVisible();
}
const polls = async () => (await mock("tg-login", {})).polls as number;

test("approving in Telegram signs the browser in and opens the page asked for @mobile", async ({
  page,
}) => {
  await start(page);
  await expectAccessible(page);
  await expect.poll(polls).toBeGreaterThan(0);
  await mock("tg-login", { status: "approved" });
  await page.waitForURL("**/saved");
  await expect(page.getByRole("heading", { name: "Saved jobs", exact: true })).toBeVisible();
});

test("a lost connection, a busy or a failing server do not end the sign-in", async ({ page }) => {
  await start(page);
  await mock("tg-login", { fail: [503, 429], status: "approved" });
  await expect.poll(() => polls().catch(() => 9)).toBeGreaterThan(0);
  await expect(alert(page)).toHaveCount(0);
  await expect(page.getByText("MANGO")).toBeVisible();
  await page.route("**/api/auth/telegram-login", (route) => route.abort("internetdisconnected"));
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByText("MANGO")).toBeVisible();
  await page.unroute("**/api/auth/telegram-login");
  await page.waitForURL("**/saved", { timeout: 25_000 });
});

test("a phone that dropped the page picks the sign-in up again @mobile", async ({ page }) => {
  await start(page);
  await page.reload();
  await expect(page.getByText("MANGO")).toBeVisible();
  await mock("tg-login", { status: "approved" });
  await page.waitForURL("**/saved");
  expect(await page.evaluate(() => sessionStorage.getItem("screed:tg-login"))).toBeNull();
});

for (const [status, text] of [
  ["refused", "Sign-in was declined in Telegram."],
  ["expired", "That sign-in expired. Start again."],
] as const)
  test(`${status}: says so, and a new sign-in works`, async ({ page }) => {
    await start(page);
    await mock("tg-login", { status });
    await expect(alert(page)).toHaveText(text);
    await page.reload();
    await expect(page.getByText("MANGO")).toBeHidden();
    await page.getByRole("button", { name: "Continue with Telegram" }).click();
    await expect(page.getByText("MANGO")).toBeVisible();
    await mock("tg-login", { status: "approved" });
    await page.waitForURL("**/saved");
  });

test("starting again leaves the wait", async ({ page }) => {
  await start(page);
  await page.getByRole("button", { name: "Start again" }).click();
  await expect(page.getByRole("button", { name: "Continue with Telegram" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Continue with Telegram" })).toBeVisible();
});

test("signing out on all devices ends every session of the account only", async ({
  page,
  browser,
}) => {
  await signIn(page, "ada@example.com", "/account");
  const phone = await (await browser.newContext()).newPage();
  await signIn(phone, "ada@example.com", "/account");
  const other = await (await browser.newContext()).newPage();
  await signIn(other, "bob@example.com", "/account");
  await page.getByRole("button", { name: "Sign out on all devices" }).click();
  await page.waitForURL("**/");
  expect((await page.context().cookies()).filter((c) => c.name === "screed_session")).toEqual([]);
  await phone.goto("/account");
  await phone.waitForURL("**/login?next=%2Faccount");
  await other.reload();
  await expect(other.getByRole("button", { name: "Sign out on all devices" })).toBeVisible();
  await Promise.all([phone.context().close(), other.context().close()]);
});

test("filters, sorting and view are back after signing in", async ({ page }) => {
  const address = "/applications?view=list&sort=company&q=R%26D";
  await page.goto(address);
  await page.waitForURL((url) => url.pathname === "/login");
  expect(new URL(page.url()).searchParams.get("next")).toBe(address);
  await page.getByRole("button", { name: "Continue with Telegram" }).click();
  await expect(page.getByText("MANGO")).toBeVisible();
  await mock("tg-login", { status: "approved" });
  await page.waitForURL((url) => url.pathname + url.search === address);
});
