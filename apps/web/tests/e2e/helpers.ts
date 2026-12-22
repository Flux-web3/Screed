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

/** WCAG 2.x A/AA checks (axe-core) on the current page. */
export async function expectAccessible(page: Page) {
  // Next.js streams metadata after the body, so wait for the title before axe looks.
  await expect(page).toHaveTitle(/\S/);
  const results = await new AxeBuilder({ page: page as never })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`),
  ).toEqual([]);
}

/** The page's own alerts (Next.js adds an empty route announcer with role=alert). */
export const alert = (page: Page) =>
  page.locator("#main").getByRole("alert").filter({ hasText: /\S/ });
