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

export async function signIn(page: Page, email = "ada@example.com", next = "/dashboard") {
  await page.goto(`/login?next=${encodeURIComponent(next)}`);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(`**${next}`);
}

/** WCAG 2.x A/AA checks (axe-core) on the current page. */
export async function expectAccessible(page: Page) {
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
