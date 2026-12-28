import { expect, test, type Page } from "@playwright/test";

import { cutOff, expectAccessible, jobId, mock, signIn } from "./helpers";

/** "Hide": clearing jobs out of the lists, and bringing them back. */
test.beforeEach(() => mock("reset"));

const items = (page: Page) => page.locator(".job-list > li");
const titles = (page: Page) => page.locator(".job-card__title").allInnerTexts();
const x = (page: Page, title: string) =>
  page.getByRole("button", { name: `Hide ${title}`, exact: true });
const undo = (page: Page) => page.getByRole("button", { name: "Undo" });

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

test("search: one press removes the card, the next job fills the page, Undo brings it back @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  await expect(items(page)).toHaveCount(20);
  const before = await titles(page);
  await expect(items(page).first().getByRole("button", { name: "Save job" })).toBeVisible();
  await x(page, before[0]!).click();
  await expect(x(page, before[0]!)).toHaveCount(0);
  await expect(page.getByText("Job hidden")).toBeVisible();
  // Twenty again: the first job of the second page moved up.
  await expect(items(page)).toHaveCount(20);
  expect((await titles(page)).slice(0, 19)).toEqual(before.slice(1));
  await expectAccessible(page);

  await undo(page).click();
  await expect.poll(() => titles(page)).toEqual(before);
  await expect(undo(page)).toHaveCount(0);
  await page.reload();
  expect(await titles(page)).toEqual(before);
});

test("hidden jobs stay away on later pages, other devices and in no one else's list", async ({
  page,
  browser,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const first = await titles(page);
  for (const title of first.slice(0, 2)) {
    await x(page, title).click();
    await expect(x(page, title)).toHaveCount(0);
    await page.waitForTimeout(450); // longer than the double-tap guard
  }
  await expect(items(page)).toHaveCount(20, { timeout: 20_000 }); // read again once for both
  await page.getByRole("link", { name: /Next page/ }).click();
  await expect(page).toHaveURL(/cursor=/);
  const all = [...first.slice(2), ...(await titles(page))];
  expect(new Set(all).size).toBe(all.length);
  expect(all).not.toContain(first[0]);

  const phone = await browser.newPage();
  await signIn(phone, "ada@example.com", "/jobs");
  expect(await titles(phone)).not.toContain(first[0]);
  await phone.close();
  const other = await browser.newPage();
  await signIn(other, "bob@example.com", "/jobs");
  expect(await titles(other)).toEqual(first);
  await other.close();
});

test("matches and dashboard: X next to Save, also on the last card of the list @mobile", async ({
  page,
}) => {
  await withPreferences(page, "/matches");
  await expect(items(page)).toHaveCount(3);
  const [best] = await titles(page);
  await x(page, best!).click();
  await expect(items(page)).toHaveCount(2);

  await page.goto("/dashboard");
  await expect(items(page)).toHaveCount(2);
  await expect(items(page).first().getByRole("button", { name: "Save job" })).toBeVisible();
  expect(await titles(page)).not.toContain(best);
  for (const left of [1, 0]) {
    await x(page, (await titles(page))[0]!).click();
    await expect(items(page)).toHaveCount(left);
    await page.waitForTimeout(450);
  }
  await expect(page.getByText("No matches yet")).toBeVisible();
  // The list is gone, the way back is not.
  await undo(page).click();
  await expect(items(page)).toHaveCount(1);
});

test("hiding many jobs in a row does not load the page again for each of them", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  let loads = 0;
  page.on("request", (request) => {
    const headers = request.headers();
    const page = new URL(request.url()).pathname === "/jobs";
    if (page && headers.rsc && !headers["next-router-prefetch"]) loads++;
  });
  for (const title of before.slice(0, 4)) {
    await x(page, title).click();
    await expect(x(page, title)).toHaveCount(0);
    await page.waitForTimeout(450); // longer than the double-tap guard
  }
  expect(loads).toBe(1);
  // The free places are filled a little later, once for all of them.
  await expect(items(page)).toHaveCount(20, { timeout: 20_000 });
  expect(loads).toBe(2);
  expect((await titles(page)).slice(0, 16)).toEqual(before.slice(4));
});

test("hiding, then leaving before the list was read again: no hidden job on the way back", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  for (const title of before.slice(0, 2)) {
    await x(page, title).click();
    await expect(x(page, title)).toHaveCount(0);
    await page.waitForTimeout(450);
  }
  await page.locator(".job-card__title a").first().click();
  await expect(page).toHaveURL(/\/jobs\/.+/);
  await page.goBack();
  await expect(items(page)).toHaveCount(20);
  await expect(x(page, before[1]!)).toHaveCount(0);
});

test("a double tap hides one job, not the one that moved under the finger", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  const box = (await x(page, before[0]!).boundingBox())!;
  await page.mouse.dblclick(box.x + box.width / 2, box.y + box.height / 2);
  await expect(x(page, before[0]!)).toHaveCount(0);
  await expect(items(page)).toHaveCount(20);
  expect(await titles(page)).toContain(before[1]);
});

test("keyboard: focus moves to the next job, Ctrl+Z undoes, and the change is announced", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await x(page, before[0]!).focus();
  await page.keyboard.press("Enter");
  await expect(x(page, before[1]!)).toBeFocused();
  await expect(page.locator('[aria-live="polite"]', { hasText: "Job hidden" })).toContainText(
    before[0]!,
  );
  await expect(items(page)).toHaveCount(20); // read again, focus kept
  await expect(x(page, before[1]!)).toBeFocused();
  await page.keyboard.press("Control+z");
  await expect(x(page, before[0]!)).toBeFocused();
  await expect.poll(() => titles(page)).toEqual(before);
});

test("Undo leaves after a few seconds, but not while it is in use", async ({ page }) => {
  await page.clock.install();
  await signIn(page, "ada@example.com", "/jobs");
  await x(page, (await titles(page))[0]!).click();
  await undo(page).focus();
  await page.clock.runFor(30_000);
  await expect(undo(page)).toBeVisible();
  await undo(page).blur();
  await page.clock.runFor(11_000);
  await expect(undo(page)).toHaveCount(0);
});

test("a failed request puts the card back and says so", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await mock("fail-hide", { fail: true });
  await x(page, before[0]!).click();
  await expect(page.getByText(/Nothing was changed/)).toContainText(before[0]!);
  await expect(x(page, before[0]!)).toBeVisible();
  expect(await titles(page)).toEqual(before);
});

test("job page: Hide and back; saved jobs keep it @mobile", async ({ page, isMobile }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Save job" }).click();
  await expect(page.getByRole("button", { name: "Saved ✓" })).toBeVisible();
  const menu = () =>
    isMobile ? page.locator(".job-bar summary").click() : Promise.resolve(undefined);
  await menu();
  await page.getByRole("button", { name: "Hide", exact: true }).click();
  await expect(page.getByText("You hid this job.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Show again" })).toBeVisible();
  await expectAccessible(page);
  await page.goto("/saved");
  await expect(items(page)).toHaveCount(1);
  await page.goto("/jobs");
  expect(await titles(page)).not.toContain("Senior Backend Engineer");
  await page.goto(`/jobs/${jobId(1)}`);
  await menu();
  await page.getByRole("button", { name: "Show again" }).click();
  await expect(page.getByText("You hid this job.")).toHaveCount(0);
});

test("Hidden jobs page: show one again, then all @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/hidden");
  await expect(page.getByRole("heading", { name: "No hidden jobs" })).toBeVisible();
  await page.goto("/jobs");
  const before = await titles(page);
  for (const title of before.slice(0, 3)) {
    await x(page, title).click();
    await expect(x(page, title)).toHaveCount(0);
    await page.waitForTimeout(450);
  }
  await page.goto("/hidden");
  const rows = page.locator("#main .rows > li");
  await expect(rows).toHaveCount(3);
  await expectAccessible(page);
  await page.getByRole("button", { name: new RegExp(`^Show again.*${before[0]}$`) }).click();
  await expect(rows).toHaveCount(2);
  await expect(page.getByText(`“${before[0]}” can appear in your lists again.`)).toBeFocused();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Show all again" }).click();
  await expect(page.getByRole("heading", { name: "No hidden jobs" })).toBeVisible();
  await page.goto("/jobs");
  expect(await titles(page)).toEqual(before);
});

test("visitors see no Hide button", async ({ page }) => {
  await page.goto("/jobs");
  await expect(items(page)).toHaveCount(20);
  await expect(page.getByRole("button", { name: /^Hide/ })).toHaveCount(0);
  await page.goto(`/jobs/${jobId(1)}`);
  await expect(page.getByRole("link", { name: "Sign in to save this job" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Hide/ })).toHaveCount(0);
});

test("small phones: nothing is cut off and the X is a full touch target", async ({ browser }) => {
  const context = await browser.newContext({ hasTouch: true, isMobile: true });
  const page = await context.newPage();
  await withPreferences(page, "/matches");
  for (const width of [320, 360, 390]) {
    await page.setViewportSize({ width, height: 700 });
    for (const path of ["/jobs", "/matches", "/dashboard"]) {
      await page.goto(path);
      const button = page.getByRole("button", { name: /^Hide / }).first();
      const box = (await button.boundingBox())!;
      // Browsers report 43.99994 for 44 when the button starts at a fraction of a pixel.
      const side = Math.round(Math.min(box.width, box.height) * 100) / 100;
      expect(side, `${path} at ${width}`).toBeGreaterThanOrEqual(44);
      expect(await cutOff(page), `${path} at ${width}`).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    }
    await page.goto("/jobs");
    await page
      .getByRole("button", { name: /^Hide / })
      .first()
      .tap();
    const box = (await undo(page).boundingBox())!;
    const bar = (await page.locator(".tabbar").boundingBox())!;
    expect(box.y + box.height).toBeLessThanOrEqual(bar.y);
    await undo(page).tap();
    await expect(undo(page)).toHaveCount(0);
  }
  await context.close();
});
