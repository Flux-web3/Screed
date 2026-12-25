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

test("an opened job leaves the list, also on Back, and is under Viewed jobs @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await open(page, before[1]);
  await page.goBack();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect.poll(async () => (await titles(page)).slice(0, 2)).toEqual([before[0], before[2]]);
  // The next job fills the place it left.
  await expect(page.locator(".job-card")).toHaveCount(before.length);
  await expect(page.getByText("Jobs you open move to Viewed jobs")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("link", { name: "See them" }).click();

  await expect(page.getByRole("heading", { level: 1, name: "Viewed jobs" })).toBeVisible();
  await expect(page.locator(".rows .item__title")).toHaveText([before[1]]);
  await expectAccessible(page);
  await page.getByRole("button", { name: `Put back ${before[1]}` }).click();
  await expect(page.getByText(`“${before[1]}” can appear in your lists again.`)).toBeVisible();
  await expect(page.getByRole("heading", { name: "No viewed jobs" })).toBeVisible();
  await page.getByRole("link", { name: "Find jobs", exact: true }).click();
  await expect.poll(() => titles(page)).toEqual(before);
});

test("the message about it is shown once, and a reload keeps the job away", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await open(page, before[0]);
  await page.goBack();
  await expect(page.getByText("Jobs you open move to Viewed jobs")).toBeVisible();
  await expect.poll(async () => (await titles(page))[0]).toBe(before[1]);
  await open(page, before[1]);
  await page.goBack();
  await expect.poll(async () => (await titles(page))[0]).toBe(before[2]);
  await expect(page.getByText("Jobs you open move to Viewed jobs")).toHaveCount(0);
  await page.reload();
  expect((await titles(page))[0]).toBe(before[2]);
  await page.goto("/viewed");
  await expect(page.locator(".rows .item__title")).toHaveText([before[1], before[0]]);
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Put all back" }).click();
  await expect(page.getByRole("heading", { name: "No viewed jobs" })).toBeVisible();
  await page.goto("/jobs");
  expect(await titles(page)).toEqual(before);
});

test("matches leave it out too, saved jobs keep it", async ({ page }) => {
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
  await page.goto("/matches");
  expect(await titles(page)).toEqual(before.slice(1));
  await page.goto("/saved");
  await expect(page.getByRole("link", { name: before[0], exact: true })).toBeVisible();
});

test("a job that could not be recorded stays in the lists", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await page.route("**/api/proxy/me/viewed-jobs/**", (route) => route.abort());
  await page.getByRole("link", { name: before[0], exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: before[0] })).toBeVisible();
  await page.goBack();
  await expect.poll(() => titles(page)).toEqual(before);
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
  expect(calls).toBe(0);
});
