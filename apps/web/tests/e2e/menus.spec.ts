import { expect, test, type Page } from "@playwright/test";

import { jobId, mock, signIn } from "./helpers";

/** Every menu and filter panel opens on the screen, on every page and at every width. */
test.beforeEach(() => mock("reset"));

const PAGES = [
  `/jobs/${jobId(1)}`,
  "/jobs",
  "/matches",
  "/saved",
  "/hidden",
  "/viewed",
  "/not-interested",
  "/searches",
  "/applications",
  "/prep",
  "/profile",
  "/profile/preferences",
  "/notifications",
  "/dashboard",
  "/documents",
];

/** Opens each menu in turn; says where one is cut off by the screen, a bar or its container. */
async function cutOff(page: Page): Promise<{ opened: number; wrong: string[] }> {
  const folds = page.locator(".filter-fold > button[aria-expanded='false']");
  while (await folds.count()) await folds.first().click();
  const menus = page.locator("details.pop:visible");
  const wrong: string[] = [];
  let opened = 0;
  for (let n = 0; n < (await menus.count()); n++) {
    const menu = menus.nth(n);
    if (await menu.evaluate((el: HTMLDetailsElement) => el.open)) continue;
    await menu.locator("> summary").click();
    await expect(menu).toHaveAttribute("open", "");
    await page.waitForTimeout(350); // The panel slides in.
    opened++;
    const problem = await menu.evaluate((el) => {
      const panel = el.lastElementChild as HTMLElement;
      if (getComputedStyle(panel).position !== "absolute") {
        const box = panel.getBoundingClientRect();
        return box.left < 0 || box.right > innerWidth ? "wider than the screen" : null;
      }
      const box = panel.getBoundingClientRect();
      const name = el.querySelector("summary")!.textContent;
      // The page's own margin on both sides, or as much on one side as on the other.
      const [left, right] = [box.left, document.documentElement.clientWidth - box.right];
      if (Math.min(left, right) < 15.5 && Math.abs(left - right) > 1)
        return `${name}: ${Math.round(left)} on the left, ${Math.round(right)} on the right`;
      if (box.left < 0 || box.right > innerWidth || box.top < 0 || box.bottom > innerHeight)
        return `${name}: ${[box.left, box.top, box.right, box.bottom].map(Math.round)}`;
      // Each corner shows the panel: nothing lies over it or cuts it.
      const corners = [
        [box.left + 14, box.top + 14],
        [box.right - 14, box.top + 14],
        [box.left + 14, box.bottom - 14],
        [box.right - 14, box.bottom - 14],
      ] as const;
      return corners.every(([x, y]) => panel.contains(document.elementFromPoint(x, y)))
        ? null
        : `${name}: covered`;
    });
    if (problem) wrong.push(problem);
    await page.keyboard.press("Escape");
  }
  return { opened, wrong };
}

for (const [width, height] of [
  [320, 568],
  [360, 740],
  [412, 915],
  [768, 1024],
  [1280, 720],
] as const)
  test(`every menu opens on the screen at ${width} by ${height}`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height });
    await signIn(page, "ada@example.com", "/dashboard");
    let opened = 0;
    const wrong: string[] = [];
    for (const path of PAGES) {
      await page.goto(path);
      const found = await cutOff(page);
      opened += found.opened;
      wrong.push(...found.wrong.map((text) => `${path} ${text}`));
    }
    expect(wrong).toEqual([]);
    expect(opened).toBeGreaterThan(8);
  });

// In Telegram, Apply is Telegram's own button. That moves "…" to the left of its bar.
for (const [width, text] of [
  [320, "100%"],
  [360, "100%"],
  [360, "130%"],
  [412, "100%"],
] as const)
  test(`the menus of a job open on the screen in Telegram at ${width}, text ${text}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 640 });
    await page.route("https://telegram.org/**", (route) => route.abort());
    await page.addInitScript(() => {
      const button = { show() {}, hide() {}, onClick() {}, offClick() {}, setParams() {} };
      (window as unknown as { Telegram: unknown }).Telegram = {
        WebApp: {
          initData: `signed=linked&hash=${"a".repeat(64)}`,
          initDataUnsafe: { start_param: "job_00000000-0000-4000-8000-000000000001" },
          ready() {},
          expand() {},
          onEvent() {},
          offEvent() {},
          BackButton: button,
          MainButton: button,
        },
      };
    });
    await page.goto("/miniapp");
    await page.waitForURL(`**/jobs/${jobId(1)}`);
    await expect(page.locator("html[data-native-action]")).toBeAttached();
    await page.addStyleTag({ content: `html { font-size: ${text} }` });
    await expect(page.locator(".job-bar details.pop > summary")).toBeVisible();
    // The actions fill the bar: as much room to the left of the first as to the right of "…".
    const [left, right] = await page.locator(".job-bar").evaluate((bar) => {
      const shown = [...bar.children].map((c) => c.getBoundingClientRect()).filter((b) => b.width);
      return [
        Math.min(...shown.map((b) => b.left)),
        innerWidth - Math.max(...shown.map((b) => b.right)),
      ] as const;
    });
    expect(Math.abs(left - right)).toBeLessThanOrEqual(1);
    const { opened, wrong } = await cutOff(page);
    expect(wrong).toEqual([]);
    expect(opened).toBe(2);
    if (process.env.SHOTS) {
      await page.locator(".job-bar details.pop > summary").click();
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${process.env.SHOTS}/job-${width}-${text}.png` });
      await page.goto("/profile");
      await page.locator(".topbar details.pop:visible, header details.pop:visible").first().click();
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${process.env.SHOTS}/profile-${width}-${text}.png` });
    }
  });
