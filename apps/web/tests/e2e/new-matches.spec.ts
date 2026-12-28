import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn } from "./helpers";

const EMAIL = "ada@example.com";

test.beforeEach(() => mock("reset"));

const section = (page: Page) => page.getByRole("region", { name: /^Found since your last visit/ });
const cards = (page: Page) => page.locator("[data-hideable]");
const shown = (page: Page) =>
  cards(page).evaluateAll((all) => all.map((card) => (card as HTMLElement).dataset.hideable!));

async function withPreferences(page: Page, count?: number) {
  await signIn(page, EMAIL);
  await page.evaluate(() =>
    fetch("/api/proxy/me/preferences", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
      body: JSON.stringify({ name: "Backend", criteria: {} }),
    }).then((r) => {
      if (!r.ok) throw new Error(String(r.status));
    }),
  );
  if (count !== undefined) await mock("new-matches", { email: EMAIL, count });
  await page.goto("/matches");
}

const visits = async () => ((await mock("visits", { email: EMAIL })) as { count: number }).count;

test("a first visit shows the ranked list as it always was and is recorded @mobile", async ({
  page,
}) => {
  await withPreferences(page);
  await expect(cards(page)).toHaveCount(3);
  await expect(page.getByText(/since your last visit/i)).toHaveCount(0);
  await expect.poll(visits).toBe(1);
});

test("new jobs stand above the best matches, each job once @mobile", async ({ page }) => {
  await withPreferences(page, 2);
  await expect(section(page).locator("[data-hideable]")).toHaveCount(2);
  await expect(section(page).getByRole("link", { name: /Show all/ })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Best matches" })).toBeVisible();
  const ids = await shown(page);
  expect(ids).toHaveLength(5);
  expect(new Set(ids).size).toBe(5);
  await expectAccessible(page);
});

test("many new jobs: five on top, all of them one press away, page by page", async ({ page }) => {
  await withPreferences(page, 21);
  await expect(section(page).locator("[data-hideable]")).toHaveCount(5);
  const ids = await shown(page);
  expect(new Set(ids).size).toBe(ids.length);

  await section(page).getByRole("link", { name: "Show all 21 newly found jobs" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Found since your last visit");
  await expect(cards(page)).toHaveCount(20);
  await expectAccessible(page);
  const all = await shown(page);
  await page.getByRole("link", { name: "Next page →" }).click();
  await expect(cards(page)).toHaveCount(1);
  all.push(...(await shown(page)));
  expect(new Set(all).size).toBe(21);
});

test("nothing new is one quiet line", async ({ page }) => {
  await withPreferences(page, 0);
  await expect(page.getByText(/No jobs found since your last visit/)).toBeVisible();
  await expect(section(page)).toHaveCount(0);
  await expect(cards(page)).toHaveCount(3);
});

test("a filtered list is exactly what was asked for", async ({ page }) => {
  await withPreferences(page, 2);
  await page.goto("/matches?min_score=1");
  await expect(cards(page)).toHaveCount(5);
  await expect(section(page)).toHaveCount(0);
});

test("a new job can be hidden and brought back", async ({ page }) => {
  await withPreferences(page, 2);
  const [firstId] = await shown(page);
  await section(page)
    .getByRole("button", { name: /^Hide / })
    .first()
    .click();
  await expect(section(page).locator("[data-hideable]")).toHaveCount(1);
  await expect(section(page).getByRole("heading", { level: 2 })).toContainText("1");
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(section(page).locator("[data-hideable]")).toHaveCount(2);
  expect((await shown(page))[0]).toBe(firstId);
});

test("without the new jobs the whole ranked list is still there", async ({ page }) => {
  await withPreferences(page, 2);
  await mock("fail-new-matches", { fail: true });
  await page.goto("/matches");
  await expect(cards(page)).toHaveCount(5);
  expect(await shown(page)).toContain(jobId(10));
});

test("small phones: the section fits", async ({ browser }) => {
  const context = await browser.newContext({ hasTouch: true, isMobile: true });
  const page = await context.newPage();
  await withPreferences(page, 7);
  for (const width of [320, 360, 390]) {
    await page.setViewportSize({ width, height: 700 });
    for (const path of ["/matches", "/matches?view=new"]) {
      await page.goto(path);
      await expect(cards(page).first()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth), path).toBe(width);
    }
  }
  await context.close();
});
