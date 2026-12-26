import { devices, expect, test, type Page } from "@playwright/test";

import { expectAccessible, mock, signIn } from "./helpers";

/** Swiping a job card with a finger. Real touch events, sent through the browser. */
const { viewport, userAgent, deviceScaleFactor, isMobile, hasTouch } = devices["Pixel 7"];
test.use({ viewport, userAgent, deviceScaleFactor, isMobile, hasTouch });
test.beforeEach(() => mock("reset"));

const items = (page: Page) => page.locator(".job-list > li");
const titles = (page: Page) => page.locator(".job-card__title").allInnerTexts();
const undo = (page: Page) => page.getByRole("button", { name: "Undo" });

async function swipe(page: Page, index: number, dx: number, dy = 0, ms = 240, from?: number) {
  const card = items(page).nth(index);
  await card.scrollIntoViewIfNeeded();
  const box = (await card.boundingBox())!;
  const x = from ?? box.x + box.width / 2 - dx / 2;
  const y = box.y + 30;
  const touch = await page.context().newCDPSession(page);
  const send = (type: string, points: { x: number; y: number }[]) =>
    touch.send("Input.dispatchTouchEvent", { type: type as "touchStart", touchPoints: points });
  const steps = 8;
  await send("touchStart", [{ x, y }]);
  for (let i = 1; i <= steps; i++) {
    await page.waitForTimeout(ms / steps);
    await send("touchMove", [{ x: x + (dx * i) / steps, y: y + (dy * i) / steps }]);
  }
  await send("touchEnd", []);
  await touch.detach();
}

test("left clears the job, Undo brings it back", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await swipe(page, 0, -220);
  await expect(page.getByText("Job hidden")).toBeVisible();
  await expect.poll(async () => (await titles(page))[0]).toBe(before[1]);
  await expect(page).toHaveURL(/\/jobs$/);
  await expectAccessible(page);
  await undo(page).click();
  await expect.poll(() => titles(page)).toEqual(before);
  await expect(items(page).first().locator(".swipe__card")).toHaveCSS("transform", "none");
  await page.reload();
  expect(await titles(page)).toEqual(before);
});

test("right opens the job and hides nothing", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const [, second] = await titles(page);
  await swipe(page, 1, 220);
  await expect(page.getByRole("heading", { level: 1, name: second })).toBeVisible();
  await page.goto("/hidden");
  await expect(page.getByRole("heading", { name: "No hidden jobs" })).toBeVisible();
});

test("a short pull, a scroll and a swipe from the edge of the screen do nothing", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await swipe(page, 1, -50, 0, 500);
  await swipe(page, 1, 50, 0, 500);
  await swipe(page, 1, -60, 260);
  await swipe(page, 1, 250, 0, 240, 8);
  await page.waitForTimeout(300);
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(undo(page)).toHaveCount(0);
  expect(await titles(page)).toEqual(before);
  // The buttons and the card itself still do what they did.
  // Now and then the browser makes no click of the first press after a flick: the page then
  // gets the finger down and up and nothing else. A person presses again, and so does this.
  const second = items(page).nth(1);
  await expect(async () => {
    const save = second.getByRole("button", { name: "Save job" });
    if (await save.isVisible()) await save.tap();
    await expect(second.getByRole("button", { name: "Saved" })).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 5000 });
  await items(page).nth(1).getByRole("link", { name: before[1], exact: true }).tap();
  await expect(page.getByRole("heading", { level: 1, name: before[1] })).toBeVisible();
});

test("a swipe that the server refuses brings the card back with the reason", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  const before = await titles(page);
  await page.route("**/api/proxy/me/hidden-jobs/**", (route) => route.abort());
  await swipe(page, 0, -220);
  await expect(page.getByText(/Nothing was changed for/)).toBeVisible();
  await expect.poll(() => titles(page)).toEqual(before);
});

test("the X tells a touch screen about swiping", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs");
  await items(page)
    .first()
    .getByRole("button", { name: /^Not interested in/ })
    .tap();
  await expect(page.getByText("Swipe left to hide, right to open.")).toBeVisible();
});

test("matches can be swiped too", async ({ page }) => {
  await signIn(page, "ada@example.com");
  await page.evaluate(() =>
    fetch("/api/proxy/me/preferences", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
      body: JSON.stringify({ name: "Backend", criteria: {} }),
    }),
  );
  await page.goto("/matches");
  await expect(items(page)).toHaveCount(3);
  await swipe(page, 0, -220);
  await expect(items(page)).toHaveCount(2);
});

test("a visitor can swipe to open, and has nothing to hide", async ({ page }) => {
  await page.goto("/jobs");
  const [first] = await titles(page);
  let calls = 0;
  page.on("request", (request) => (calls += request.url().includes("hidden-jobs") ? 1 : 0));
  await swipe(page, 0, -220);
  await page.waitForTimeout(400);
  expect(calls).toBe(0);
  expect((await titles(page))[0]).toBe(first);
  await swipe(page, 0, 220);
  await expect(page.getByRole("heading", { level: 1, name: first })).toBeVisible();
});
