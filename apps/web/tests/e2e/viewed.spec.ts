import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, mock, signIn } from "./helpers";

test.beforeEach(() => mock("reset"));

type Titles = [string, string, string, ...string[]];
const titles = async (page: Page) =>
  (await page.locator(".job-card__title").allInnerTexts()) as Titles;
const recorded = (page: Page) =>
  page.waitForResponse(
    (r) => r.url().includes("/me/viewed-jobs/") && r.request().method() === "PUT",
  );

async function open(page: Page, title: string) {
  const done = recorded(page);
  await page.getByRole("link", { name: title, exact: true }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
  expect((await done).status()).toBe(204);
}

const card = (page: Page, title: string) =>
  page.locator(".job-card", { has: page.getByRole("link", { name: title, exact: true }) }).first();
const label = (page: Page, title: string) => card(page, title).getByText("Viewed", { exact: true });
const labels = (page: Page) => page.locator(".job-card").getByText("Viewed", { exact: true });

test("an opened job stays in the search with a label, and can be marked as unviewed @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await expect(labels(page)).toHaveCount(0);
  await open(page, before[1]);
  await page.goBack();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(label(page, before[1])).toBeVisible();
  await expect(labels(page)).toHaveCount(1);
  expect(await titles(page)).toEqual(before);
  await expectAccessible(page);
  await page.reload();
  await expect(label(page, before[1])).toBeVisible();
  expect(await titles(page)).toEqual(before);

  await page.goto("/viewed");
  await expect(page.locator(".rows .item__title")).toHaveText([before[1]]);
  await expectAccessible(page);
  await page.getByRole("button", { name: `Mark as unviewed ${before[1]}` }).click();
  await expect(page.getByText(`“${before[1]}” is marked as unviewed.`)).toBeVisible();
  await expect(page.getByRole("heading", { name: "No viewed jobs" })).toBeVisible();
  await page.getByRole("link", { name: "Find jobs", exact: true }).click();
  await expect.poll(() => titles(page)).toEqual(before);
  await expect(labels(page)).toHaveCount(0);
});

test("the job's own page takes the label back, and opening it again sets it", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await open(page, before[0]);
  await page.getByRole("button", { name: "Mark as unviewed" }).click();
  await expect(page.getByText("Marked as unviewed")).toBeFocused();
  await expectAccessible(page);
  await page.goBack();
  await expect.poll(() => titles(page)).toEqual(before);
  await expect(labels(page)).toHaveCount(0);
  await open(page, before[0]);
  await page.goBack();
  await expect(label(page, before[0])).toBeVisible();
});

test("all can be marked as unviewed, and the last opened is first", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  for (const title of before.slice(0, 2)) {
    await open(page, title);
    await page.goBack();
    await expect(label(page, title)).toBeVisible();
  }
  await page.goto("/viewed");
  await expect(page.locator(".rows .item__title")).toHaveText([before[1], before[0]]);
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Mark all as unviewed" }).click();
  await expect(page.getByRole("heading", { name: "No viewed jobs" })).toBeVisible();
  await page.goto("/jobs");
  expect(await titles(page)).toEqual(before);
  await expect(labels(page)).toHaveCount(0);
});

test("matches and saved jobs keep it, labelled, in the same place", async ({ page }) => {
  await signIn(page, "ada@example.com");
  await page.evaluate(() =>
    fetch("/api/proxy/me/preferences", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
      body: JSON.stringify({ name: "Backend", criteria: {} }),
    }),
  );
  await page.goto("/matches");
  const before = await titles(page);
  await page.getByRole("button", { name: "Save job" }).first().click();
  await expect(page.getByRole("button", { name: "Saved" })).toBeVisible();
  await open(page, before[0]);
  for (const path of ["/matches", "/saved"]) {
    await page.goto(path);
    await expect(label(page, before[0])).toBeVisible();
    await expect(labels(page)).toHaveCount(1);
  }
  await page.goto("/matches");
  expect(await titles(page)).toEqual(before);
});

test("viewed and hidden are separate", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await open(page, before[0]);
  await page.goBack();
  await expect(label(page, before[0])).toBeVisible();
  await page
    .getByRole("button", { name: `Not interested in ${before[0]}` })
    .first()
    .click();
  await expect.poll(async () => (await titles(page))[0]).toBe(before[1]);
  await page.goto("/viewed");
  await expect(page.locator(".rows .item__title")).toHaveText([before[0]]);
  await page.goto("/hidden");
  await page.getByRole("button", { name: `Show again ${before[0]}` }).click();
  await expect(page.getByRole("heading", { name: "No hidden jobs" })).toBeVisible();
  await page.goto("/jobs");
  expect(await titles(page)).toEqual(before);
  await expect(label(page, before[0])).toBeVisible();
});

test("the label is there after signing in again, and not for the next person", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await open(page, before[0]);
  await page.locator("summary", { hasText: "Account" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/$/);
  await signIn(page, "grace@example.com", "/jobs");
  await expect.poll(() => titles(page)).toEqual(before);
  await expect(labels(page)).toHaveCount(0);
  await page.context().clearCookies();
  await signIn(page, "ada@example.com", "/jobs");
  await expect(label(page, before[0])).toBeVisible();
});

test("a job that could not be recorded has no label", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await page.route("**/api/proxy/me/viewed-jobs/**", (route) => route.abort());
  await page.getByRole("link", { name: before[0], exact: true }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: before[0] })).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark as unviewed" })).toHaveCount(0);
  await page.goBack();
  await expect.poll(() => titles(page)).toEqual(before);
  await expect(labels(page)).toHaveCount(0);
});

test("nothing is recorded for a visitor", async ({ page }) => {
  let calls = 0;
  page.on("request", (request) => (calls += request.url().includes("viewed-jobs") ? 1 : 0));
  await page.goto("/jobs");
  const before = await titles(page);
  await page.getByRole("link", { name: before[0], exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: before[0] })).toBeVisible();
  await page.goBack();
  await expect.poll(() => titles(page)).toEqual(before);
  await expect(labels(page)).toHaveCount(0);
  expect(calls).toBe(0);
});
