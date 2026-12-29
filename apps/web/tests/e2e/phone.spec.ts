import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, jobId, mock, open, signIn } from "./helpers";

/** What a phone shows first, and that nothing is lost for it. */
test.beforeEach(() => mock("reset"));
test.use({ viewport: { width: 360, height: 740 }, hasTouch: true });

const sideways = (page: Page) =>
  page.evaluate(() => [
    document.documentElement.scrollWidth - window.innerWidth,
    ...[...document.querySelectorAll(".topbar, .section-nav ul")].map(
      (row) => row.scrollWidth - row.clientWidth,
    ),
    // The sections end before the search button starts.
    ...[...document.querySelectorAll(".section-nav :is(a, summary)")]
      .filter((tab) => tab.checkVisibility())
      .map(
        (tab) =>
          tab.getBoundingClientRect().right -
          document.querySelector(".topbar .icon-button")!.getBoundingClientRect().left,
      ),
  ]);

test("search: one button holds the filters, and they still work @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const search = page.getByRole("search", { name: "Job search" });
  await expect(search.getByRole("button")).toHaveCount(2); // Search, Filters
  const filters = search.getByRole("button", { name: /^Filters/ });
  await expect(filters).toHaveAttribute("aria-expanded", "false");
  await filters.click();
  await expect(filters).toHaveAttribute("aria-expanded", "true");
  await open(page, "Arrangement");
  await search.getByRole("checkbox", { name: "Remote" }).check();
  await search.getByLabel("Date posted").selectOption("7");
  await expectAccessible(page);
  await search.getByRole("button", { name: "Show results" }).click();
  await expect(page).toHaveURL(/work_mode=remote/);
  await expect(page).toHaveURL(/posted_within_days=7/);
  await expect(filters).toHaveText("Filters and sorting (2)");
});

test("the sections beside the current one open from a menu, without sideways scrolling @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/matches");
  const sections = page.getByRole("navigation", { name: "Discover sections" });
  await expect(sections.getByRole("link")).toHaveText(["Matches", "Search jobs"]);
  await sections.locator("summary").click();
  await sections.getByRole("link", { name: "Hidden jobs" }).click();
  await page.waitForURL("**/hidden");
  await expect(sections.locator("summary")).toContainText("Hidden jobs");
  await expect(sections.locator("details")).not.toHaveAttribute("open");
  for (const width of [320, 360, 412, 700])
    for (const path of [
      "/hidden",
      "/profile/experience",
      "/prep/answers",
      "/applications",
      "/notifications",
    ]) {
      await page.setViewportSize({ width, height: 740 });
      await page.goto(path);
      expect(Math.max(...(await sideways(page))), `${path} at ${width}`).toBeLessThanOrEqual(0);
    }
});

test("a closed section opens with a press, a key or a link to it @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/notifications");
  const history = page.getByRole("button", { name: "Alert history" });
  await expect(history).toHaveAttribute("aria-expanded", "false");
  await history.press("Enter");
  await expect(history).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("heading", { name: "Alert history" })).toBeVisible();
  await expectAccessible(page);

  await page.goto(`/jobs/${jobId(1)}`);
  await open(page, "actions");
  await page.getByRole("button", { name: "Prepare for interview" }).click();
  await page.waitForURL(/\/prep\/[0-9a-f-]{36}$/);
  const questions = page.getByRole("button", { name: /^Questions to prepare/ });
  await expect(questions).toHaveAttribute("aria-expanded", "false");
  await page
    .getByRole("list", { name: "Preparation stages" })
    .getByRole("link", { name: "Answers" })
    .click();
  await expect(questions).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText("Why this question").first()).toBeVisible();
});

test("a wide screen shows every section and no fold buttons", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await signIn(page, "ada@example.com", "/notifications");
  await expect(page.getByRole("heading", { name: "Alert history" })).toBeVisible();
  // Found, not published: the alert says nothing about the age of the advert.
  await expect(page.getByRole("cell", { name: "Match found" }).first()).toBeVisible();
  await expect(page.getByText("New match")).toHaveCount(0);
  await expect(page.locator(".fold__body").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Alert history" })).toHaveCount(0);
  await page.goto("/jobs");
  await expect(page.getByRole("button", { name: /^Filters/ })).toHaveCount(0);
  await expect(page.locator("details.pop > summary", { hasText: "Arrangement" })).toBeVisible();
});

test("without JavaScript a phone shows everything", async ({ browser }) => {
  const context = await browser.newContext({
    javaScriptEnabled: false,
    viewport: { width: 360, height: 740 },
  });
  const page = await context.newPage();
  await page.goto("/jobs");
  const arrangement = page.locator("details.pop > summary", { hasText: "Arrangement" });
  await expect(arrangement).toBeVisible();
  await arrangement.press("Enter"); // a click waits for page scripts that never run here
  await expect(page.getByRole("button", { name: "Show results" }).first()).toBeVisible();
  await context.close();
});

test("a press anywhere on a card opens the job; its buttons do their own work @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const card = page.locator(".job-card").first();
  await card.getByRole("button", { name: "Save job" }).click();
  await expect(card.getByRole("button", { name: /^Saved/ })).toBeVisible();
  expect(new URL(page.url()).pathname).toBe("/jobs");
  // Beside the facts, where the card has no words.
  const box = (await card.boundingBox())!;
  await card.click({ position: { x: box.width - 12, y: 60 } });
  await page.waitForURL(/\/jobs\/[0-9a-f-]{36}$/);
});
