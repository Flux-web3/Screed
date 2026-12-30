import { expect, test, type Page } from "@playwright/test";

import { cutOff, expectAccessible, jobId, mock, signIn } from "./helpers";

/** "Not interested": the job stays where it is, labelled, and brings no more alerts. */
test.beforeEach(() => mock("reset"));

type Titles = [string, string, string, ...string[]];
const titles = async (page: Page) =>
  (await page.locator(".job-card__title").allInnerTexts()) as Titles;
const card = (page: Page, title: string) =>
  page.locator(".job-card", { has: page.getByRole("link", { name: title, exact: true }) }).first();
const label = (page: Page, title: string, text = "Not interested") =>
  card(page, title).locator(".badge").getByText(text, { exact: true });
const labels = (page: Page) => page.locator(".job-card .badge", { hasText: "Not interested" });
const mark = (page: Page, title: string) =>
  page.getByRole("button", { name: `Not interested in ${title}`, exact: true });
const unmark = (page: Page, title: string) =>
  page.getByRole("button", { name: `Remove “Not interested” from ${title}`, exact: true });
const rows = (page: Page) => page.locator("#main .rows > li");

async function withPreferences(page: Page, next: string) {
  await signIn(page, "ada@example.com", next);
  await page.evaluate(() =>
    fetch("/api/proxy/me/preferences", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
      body: JSON.stringify({ name: "Backend", criteria: {} }),
    }).then((r) => {
      if (!r.ok) throw new Error(String(r.status));
    }),
  );
  await page.goto(next);
}

test("search: the card stays in its place with a label, and the same button takes it back @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await expect(labels(page)).toHaveCount(0);
  await mark(page, before[1]).click();
  await expect(label(page, before[1])).toBeVisible();
  await expect(labels(page)).toHaveCount(1);
  await expect(unmark(page, before[1])).toBeVisible();
  // It is not hidden: no card moved, and nothing offers to bring one back.
  expect(await titles(page)).toEqual(before);
  await expect(page.getByText("Job hidden")).toHaveCount(0);
  await expectAccessible(page);
  await page.reload();
  await expect(label(page, before[1])).toBeVisible();
  expect(await titles(page)).toEqual(before);

  await unmark(page, before[1]).click();
  await expect(mark(page, before[1])).toBeVisible();
  await expect(labels(page)).toHaveCount(0);
  await page.reload();
  await expect(labels(page)).toHaveCount(0);
});

test("matches keep the job, its place and its score @mobile", async ({ page }) => {
  await withPreferences(page, "/matches");
  const before = await titles(page);
  const aside = card(page, before[0]).locator(".job-card__aside > :first-child");
  const score = await aside.innerText();
  expect(score).toMatch(/\d/);
  await mark(page, before[0]).click();
  await page.goto("/matches");
  await expect(label(page, before[0])).toBeVisible();
  expect(await titles(page)).toEqual(before);
  expect(await aside.innerText()).toBe(score);
  // Home recommends, so it goes on to the next ones.
  await page.goto("/dashboard");
  await expect(card(page, before[1])).toBeVisible();
  await expect(card(page, before[0])).toHaveCount(0);
});

test("keyboard: both actions are reached and pressed, each keeps the focus and is announced", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  const hide = page.getByRole("button", { name: `Hide ${before[0]}`, exact: true });
  await hide.focus();
  await page.keyboard.press("Tab");
  await expect(mark(page, before[0])).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(unmark(page, before[0])).toBeFocused();
  const status = card(page, before[0]).locator('.job-card__more [role="status"]');
  await expect(status).toHaveText(
    "Marked “Not interested”. SCREED no longer recommends this job. It stays in your search and matches.",
  );
  await page.keyboard.press("Space");
  await expect(mark(page, before[0])).toBeFocused();
  await expect(status).toContainText("“Not interested” removed.");
  await page.keyboard.press("Shift+Tab");
  await expect(hide).toBeFocused();
});

test("job page: marked and taken back there; the list says so on Back @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  const link = (title: string) => page.getByRole("link", { name: title, exact: true }).first();
  await link(before[0]).click();
  await expect(page.getByRole("heading", { level: 1, name: before[0] })).toBeVisible();
  await page.getByRole("button", { name: "Not interested", exact: true }).click();
  await expect(page.getByText("You marked this job “Not interested”.")).toBeVisible();
  await expect(page.getByText("You hid this job.")).toHaveCount(0);
  await expectAccessible(page);
  await page.goBack();
  await expect(label(page, before[0])).toBeVisible();
  await expect(label(page, before[0], "Viewed")).toBeVisible();
  // A second one, so that "Back" to the first reading of the list has two to put right.
  await link(before[2]).click();
  await expect(page.getByRole("heading", { level: 1, name: before[2] })).toBeVisible();
  await page.getByRole("button", { name: "Not interested", exact: true }).click();
  await expect(page.getByText("You marked this job “Not interested”.")).toBeVisible();
  await page.goBack();
  await expect(labels(page)).toHaveCount(2);
  expect(await titles(page)).toEqual(before);

  await link(before[0]).click();
  await expect(page.getByRole("heading", { level: 1, name: before[0] })).toBeVisible();
  await page.getByRole("button", { name: "Remove “Not interested”", exact: true }).click();
  await expect(page.getByText("You marked this job “Not interested”.")).toHaveCount(0);
  await page.goBack();
  await expect(label(page, before[2])).toBeVisible();
  await expect(labels(page)).toHaveCount(1);
});

test("Not interested page: found in the menu, one removed, then all @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/not-interested");
  await expect(
    page.getByRole("heading", { name: "No jobs marked “Not interested”" }),
  ).toBeVisible();
  await expectAccessible(page);
  await page.goto("/jobs");
  const before = await titles(page);
  for (const title of before.slice(0, 3)) {
    await mark(page, title).click();
    await expect(label(page, title)).toBeVisible();
  }
  const sections = page.getByRole("navigation", { name: "Discover sections" });
  if (await sections.locator("summary").isVisible()) await sections.locator("summary").click();
  await sections.getByRole("link", { name: "Not interested" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Not interested" })).toBeVisible();
  await expect(page.locator(".rows .item__title")).toHaveText([before[2], before[1], before[0]]);
  await expectAccessible(page);
  await page.getByRole("button", { name: `Remove “Not interested” ${before[0]}` }).click();
  await expect(rows(page)).toHaveCount(2);
  await expect(page.getByText(`“${before[0]}” can be recommended to you again.`)).toBeFocused();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Remove all" }).click();
  await expect(
    page.getByRole("heading", { name: "No jobs marked “Not interested”" }),
  ).toBeVisible();
  await page.goto("/jobs");
  expect(await titles(page)).toEqual(before);
  await expect(labels(page)).toHaveCount(0);
});

test("the three states are separate, and each page shows the others @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  const target = before[0];
  const recorded = page.waitForResponse(
    (r) => r.url().includes("/me/viewed-jobs/") && r.request().method() === "PUT",
  );
  await page.getByRole("link", { name: target, exact: true }).first().click();
  await recorded;
  await page.goto("/jobs");
  await mark(page, target).click();
  await expect(label(page, target)).toBeVisible();
  await page.getByRole("button", { name: `Hide ${target}`, exact: true }).click();
  await expect.poll(async () => (await titles(page))[0]).toBe(before[1]);
  await page.waitForLoadState("networkidle");

  const others = {
    "/viewed": ["Not interested", "Hidden"],
    "/not-interested": ["Viewed", "Hidden"],
    "/hidden": ["Viewed", "Not interested"],
  };
  for (const [path, badges] of Object.entries(others)) {
    await page.goto(path);
    await expect(page.locator(".rows .item__title")).toHaveText([target]);
    await expect(rows(page).locator(".badge")).toHaveText(badges);
    await expectAccessible(page);
  }
  // Shown again, it has both labels; taking one off leaves the other.
  await page.getByRole("button", { name: `Show again ${target}` }).click();
  await expect(page.getByRole("heading", { name: "No hidden jobs" })).toBeVisible();
  await page.goto("/jobs");
  expect(await titles(page)).toEqual(before);
  await expect(label(page, target)).toBeVisible();
  await expect(label(page, target, "Viewed")).toBeVisible();
  await page.goto("/viewed");
  await page.getByRole("button", { name: `Mark as unviewed ${target}` }).click();
  await expect(page.getByRole("heading", { name: "No viewed jobs" })).toBeVisible();
  await page.goto("/jobs");
  await expect(label(page, target)).toBeVisible();
  await expect(label(page, target, "Viewed")).toHaveCount(0);
});

test("the label is not there for the next person on this tab", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const [title] = await titles(page);
  await mark(page, title).click();
  await expect(label(page, title)).toBeVisible();
  await page.locator("summary", { hasText: "Account" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/$/);
  await signIn(page, "grace@example.com", "/jobs");
  await expect(mark(page, title)).toBeVisible();
  await expect(labels(page)).toHaveCount(0);
  await page.context().clearCookies();
  await signIn(page, "ada@example.com", "/jobs");
  await expect(label(page, title)).toBeVisible();
});

test("a failed request changes nothing and says so", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const [title] = await titles(page);
  await mock("fail-hide", { fail: true });
  await mark(page, title).click();
  await expect(card(page, title).getByText("SCREED is busy. Please try again.")).toBeVisible();
  await expect(mark(page, title)).toBeVisible();
  await expect(labels(page)).toHaveCount(0);
});

test("small phones: nothing is cut off, before or after, and the button is a full touch target", async ({
  browser,
}) => {
  const context = await browser.newContext({ hasTouch: true, isMobile: true });
  const page = await context.newPage();
  await withPreferences(page, "/matches");
  for (const width of [320, 360, 390]) {
    await page.setViewportSize({ width, height: 700 });
    for (const path of ["/jobs", "/matches", "/dashboard", `/jobs/${jobId(1)}`]) {
      await page.goto(path);
      const buttons = page.locator("#main").getByRole("button", { name: /^Remove “Not/ });
      for (const [name, after] of [
        [/^Not interested/, 1],
        [/^Remove “Not interested”/, 0],
      ] as const) {
        const button = page.locator("#main").getByRole("button", { name }).first();
        const box = (await button.boundingBox())!;
        expect(Math.round(box.height * 100) / 100, `${path} at ${width}`).toBeGreaterThanOrEqual(
          44,
        );
        expect(await cutOff(page), `${path} at ${width}`).toEqual([]);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
        await button.tap();
        // Home only recommends: the job leaves it, and is taken back on its own page.
        if (path === "/dashboard") break;
        await expect(buttons).toHaveCount(after);
      }
      if (path === "/dashboard") {
        await expect(page.getByRole("status").filter({ hasText: "Marked" })).toHaveCount(0);
        await page.goto("/not-interested");
        await expect(rows(page)).toHaveCount(1);
        await rows(page)
          .getByRole("button", { name: /^Remove/ })
          .tap();
      } else {
        await page.goto("/not-interested");
      }
      await expect(rows(page)).toHaveCount(0);
    }
  }
  await context.close();
});

test("job page: the menu of the action bar stays in reach at every width and in every state", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  const bar = page.locator(".job-bar");
  const usable = async (state: string) => {
    for (const width of [800, 900, 1024, 1280, 1600]) {
      await page.setViewportSize({ width, height: 900 });
      await page.reload();
      await bar.locator("summary").click();
      await bar.getByRole("button", { name: "Report a problem" }).click();
      const send = bar.getByRole("button", { name: "Send report" });
      await expect(send).toBeVisible();
      // Fails when something lies over the form, such as the side menu.
      await send.click({ trial: true, timeout: 3000 }).catch(() => {
        throw new Error(`the form is covered at ${width}, ${state}`);
      });
    }
    await page.reload();
  };
  await usable("no state");
  await page.getByRole("button", { name: "Not interested", exact: true }).click();
  await expect(page.getByText("You marked this job “Not interested”.")).toBeVisible();
  await usable("not interested");
  await page.getByRole("button", { name: "Hide", exact: true }).click();
  await expect(page.getByText("You hid this job.")).toBeVisible();
  await usable("hidden too");
});
