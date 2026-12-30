import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export const MOCK = "http://127.0.0.1:4010";
export const PASSWORD = "correct horse battery staple";
export const jobId = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

export async function mock(path: string, body?: unknown) {
  const response = await fetch(`${MOCK}/__mock/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return response.status === 204 ? null : response.json();
}

/**
 * Sign in. Product pages require a linked Telegram account, so by default the
 * account is linked first (through the mock API, as the bot would). Pass
 * `{ linked: false }` to exercise the onboarding gate.
 */
export async function signIn(
  page: Page,
  email = "ada@example.com",
  next = "/dashboard",
  { linked = true }: { linked?: boolean } = {},
) {
  if (linked) await mock("link-telegram", { email });
  await page.goto(`/login?next=${encodeURIComponent(next)}`);
  await page.locator("details.auth__alt > summary").click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (linked || next === "/telegram" || next === "/account") await page.waitForURL(`**${next}`);
  else await page.waitForURL(`**/telegram?next=${encodeURIComponent(next)}`);
}

/** Open a menu or a filter panel by its label. */
export const open = (page: Page, label: string | RegExp) =>
  page.locator("details.pop > summary").filter({ hasText: label, visible: true }).click();

/** Open a section that a phone shows closed under its heading. It is always open on a wide screen. */
export async function unfold(page: Page, ...titles: string[]) {
  for (const title of titles) {
    const button = page.locator(".fold__button").filter({ hasText: title });
    await button.waitFor({ state: "attached" });
    if ((await button.isVisible()) && (await button.getAttribute("aria-expanded")) === "false")
      await button.click();
  }
}

/**
 * No axe violation anywhere on the page. The window is made as tall as the page first:
 * axe measures the part of a control that a fixed bar leaves uncovered, so otherwise the
 * result for target size would depend on where the page happens to be scrolled.
 */
export async function expectAccessible(page: Page) {
  const size = page.viewportSize();
  if (size) {
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    await page.setViewportSize({ width: size.width, height: Math.max(size.height, height) });
  }
  const violations = async () => {
    // Next.js streams metadata after the body, so wait for the title before axe looks.
    await expect(page).toHaveTitle(/\S/);
    const results = await new AxeBuilder({ page: page as never })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
      .analyze();
    return results.violations.map(
      (v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`,
    );
  };
  let found = await violations();
  // A refresh after saving replaces the title and can leave it out for an instant
  // while axe looks. Only then, look again; a page without a title still fails.
  if (found.length === 1 && found[0] === "document-title: html") found = await violations();
  if (size) await page.setViewportSize(size);
  expect(found).toEqual([]);
}

/** The page's own alerts (Next.js adds an empty route announcer with role=alert). */
export const alert = (page: Page) =>
  page.locator("#main").getByRole("alert").filter({ hasText: /\S/ });

/** Controls that are shown but reach past the side of the window, outside any scrolling strip. */
export const cutOff = (page: Page) =>
  page.evaluate(() => {
    const scrolls = (el: Element | null): boolean =>
      !!el &&
      el !== document.body &&
      (/auto|scroll/.test(getComputedStyle(el).overflowX) || scrolls(el.parentElement));
    return [...document.querySelectorAll("a, button, summary, input, select, textarea")]
      .filter((el) => {
        const box = el.getBoundingClientRect();
        const outside = box.right > document.documentElement.clientWidth + 1 || box.left < -1;
        // Text wider than the control it labels.
        const spills =
          /^(A|BUTTON|SUMMARY)$/.test(el.tagName) &&
          getComputedStyle(el).display !== "inline" &&
          !el.querySelector(".visually-hidden") &&
          el.scrollWidth > el.clientWidth + 1;
        const cut = (outside && !scrolls(el.parentElement)) || spills;
        return el.checkVisibility() && box.width > 1 && cut;
      })
      .map((el) => el.textContent?.trim() || el.getAttribute("aria-label") || el.tagName);
  });

/** The search as the owner described it: each search adds to the list below the boxes. */
export async function buildSearch(page: Page) {
  const words = page.getByLabel("Keywords");
  const where = page.getByLabel("Location", { exact: true });
  const list = page.getByRole("list", { name: "Active filters" }).getByRole("listitem");
  const search = page.getByRole("button", { name: "Search", exact: true });
  const shows = async (address: string, chips: RegExp[]) => {
    await expect(page).toHaveURL((url) => url.pathname + url.search === address);
    await expect(list).toHaveText(chips);
    await expect(words).toHaveValue("");
    await expect(where).toHaveValue("");
    const wide = () => document.documentElement.scrollWidth - window.innerWidth;
    expect(await page.evaluate(wide)).toBeLessThanOrEqual(0);
  };
  await page.goto("/jobs");
  await words.fill("Product manager");
  await where.fill("EMEA");
  await search.click();
  await shows("/jobs?q=Product+manager&place=EMEA", [/Product manager/, /EMEA/]);
  await where.fill("Nigeria");
  await search.click();
  await shows("/jobs?q=Product+manager&place=EMEA&place=Nigeria", [
    /Product manager/,
    /EMEA/,
    /Nigeria/,
  ]);
  await words.fill("Data analyst");
  await search.click();
  await shows("/jobs?q=Product+manager&q=Data+analyst&place=EMEA&place=Nigeria", [
    /Product manager/,
    /Data analyst/,
    /EMEA/,
    /Nigeria/,
  ]);
  await expectAccessible(page);
  await page.getByRole("link", { name: "Remove filter: EMEA" }).click();
  await shows("/jobs?q=Product+manager&q=Data+analyst&place=Nigeria", [
    /Product manager/,
    /Data analyst/,
    /Nigeria/,
  ]);
  await page.getByRole("link", { name: "Clear all", exact: true }).click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(list).toHaveCount(0);
}
