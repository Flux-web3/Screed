import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, jobId, mock, open, signIn } from "./helpers";

/** "Date posted" on every page that lists jobs, and what is left of a job older than 30 days. */
test.beforeEach(() => mock("reset"));

const titles = (page: Page) => page.locator(".job-card__title");
const posted = (page: Page) => page.getByLabel("Date posted", { exact: true });

const call = (page: Page, path: string, method: string, body?: unknown) =>
  page.evaluate(
    ([path, method, body]) =>
      fetch(`/api/proxy/${path}`, {
        method: method as string,
        headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
        body: body ? JSON.stringify(body) : undefined,
      }).then((r) => {
        if (!r.ok) throw new Error(String(r.status));
      }),
    [path, method, body] as const,
  );

test("search: date posted is a filter of its own, with every range and all eligible jobs @mobile", async ({
  page,
}) => {
  await page.goto("/jobs");
  const fold = page.getByRole("button", { name: "Filters and sorting" });
  if (await fold.isVisible()) await fold.click();
  await expect(posted(page).locator("option")).toHaveText([
    "All eligible jobs",
    "Last 24 hours",
    "Last 3 days",
    "Last 7 days",
    "Last 14 days",
    "Last 30 days",
  ]);
  await expectAccessible(page);
  await posted(page).selectOption({ label: "Last 3 days" });
  await page.locator(".search__apply-all").click();
  await expect(page).toHaveURL(/posted_within_days=3/);
  await expect(titles(page)).toHaveText(["Senior Backend Engineer", "Frontend Engineer"]);
  await page.getByRole("link", { name: "Remove filter: Last 3 days" }).click();
  await expect(titles(page)).toHaveCount(20);

  await page.goto("/jobs?q=engineer");
  if (await fold.isVisible()) await fold.click();
  await page.getByLabel("Sort by").selectOption({ label: "Date posted, newest first" });
  await page.locator(".search__apply-all").click();
  await expect(page).toHaveURL(/q=engineer.*sort=recent/);
});

test("matches: filtered by date posted and sorted by it", async ({ page }) => {
  await signIn(page, "ada@example.com", "/matches");
  await call(page, "me/preferences", "POST", { name: "Backend", criteria: {} });
  await page.goto("/matches");
  await expect(titles(page)).toHaveText([
    "Senior Backend Engineer",
    "Frontend Engineer",
    "DevOps Engineer",
  ]);
  await open(page, "Filters");
  await posted(page).selectOption({ label: "Last 3 days" });
  await page.getByLabel("Sort by").selectOption({ label: "Date posted, newest first" });
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page).toHaveURL(/sort=posted/);
  await expect(titles(page)).toHaveText(["Frontend Engineer", "Senior Backend Engineer"]);
});

test("saved jobs: filtered and sorted by date posted, and an old advert stays @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/saved");
  for (const n of [1, 90, 2, 91]) await call(page, `me/saved-jobs/${jobId(n)}`, "PUT");
  await page.goto("/saved");
  await expect(titles(page)).toHaveCount(4);
  for (const title of ["Archivist", "Curator"])
    await expect(page.locator(".job-card", { hasText: title })).toContainText("No longer active");
  await page.getByLabel("Status").selectOption("true");
  await page.getByRole("button", { name: "Show", exact: true }).click();
  await expect(titles(page)).toHaveText(["Senior Backend Engineer", "Frontend Engineer"]);
  await expectAccessible(page);

  await page.getByLabel("Status").selectOption("");
  await page.getByLabel("Sort by").selectOption("posted");
  await page.getByRole("button", { name: "Show", exact: true }).click();
  await expect(titles(page)).toHaveText([
    "Frontend Engineer",
    "Senior Backend Engineer",
    "Archivist",
    "Curator",
  ]);
  await posted(page).selectOption("1");
  await page.getByRole("button", { name: "Show", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "No saved jobs match these filters" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "See all saved jobs" }).click();
  await expect(titles(page)).toHaveCount(4);
});

for (const [n, title, why] of [
  [90, "Archivist", "first published on 10 Nov 2026, more than 30 days ago"],
  [91, "Curator", "its publication date is not known"],
  [93, "Bookbinder", "its publication date is not known"],
  [94, "Conservator", "This job is closed"],
  [95, "Registrar", "first published on 1 Sept 2026, more than 30 days ago"],
] as const)
  test(`${title}: the page of a job that is no longer offered says why and has no Apply`, async ({
    page,
  }) => {
    await page.goto(`/jobs/${jobId(n)}`);
    await expect(page.getByRole("status").filter({ hasText: why })).toBeVisible();
    await expect(page.locator("main")).not.toContainText(/null|recruiting again|confirmed on/i);
    await expect(page.getByRole("link", { name: /Apply|full advert/ })).toHaveCount(0);
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
    await expect(page.locator('script[type="application/ld+json"]')).toHaveCount(0);
    await page.goto(`/jobs?q=${title}`);
    await expect(titles(page)).toHaveCount(0);
  });

test("an old advert that is recruiting again says since when, and can be applied to", async ({
  page,
}) => {
  await page.goto(`/jobs/${jobId(92)}`);
  await expect(page.getByText("started recruiting again on 15 Dec 2026")).toBeVisible();
  await expect(page.getByText("confirmed on 16 Dec 2026 that applications are open")).toBeVisible();
  await expect(page.getByText("The advert was first published on 1 Oct 2026.")).toBeVisible();
  await expect(page.getByText(/^Posted \d+ days ago$/)).toBeVisible();
  await expect(page.locator("#job-apply")).toBeVisible();
  const data = await page.locator('script[type="application/ld+json"]').textContent();
  expect(JSON.parse(data!).datePosted).toBe("2026-10-01T08:00:00Z");
});

test("the card of such an advert states both dates, and it is not among the new ones @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/saved");
  for (const n of [1, 92]) await call(page, `me/saved-jobs/${jobId(n)}`, "PUT");
  await page.goto("/saved?sort=posted");
  await expect(titles(page)).toHaveText(["Senior Backend Engineer", "Librarian"]);
  const card = page.locator(".job-card", { hasText: "Librarian" });
  await expect(card).toContainText("Recruiting again since 15 Dec 2026");
  await expect(card.getByText(/^Posted \d+ days ago$/)).toBeVisible();
  await expect(page.locator(".job-card", { hasText: "Backend" })).not.toContainText("Recruiting");
  await expectAccessible(page);
  for (const days of [1, 30]) {
    await page.goto(`/saved?posted_within_days=${days}`);
    await expect(card).toHaveCount(0);
  }
});

test("a card says recruiting again only while the job is offered @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/saved");
  for (const n of [92, 93, 94, 95]) await call(page, `me/saved-jobs/${jobId(n)}`, "PUT");
  await page.goto("/saved");
  await expect(titles(page)).toHaveCount(4);
  const card = (title: string) => page.locator(".job-card", { hasText: title });
  await expect(card("Librarian")).toContainText("Recruiting again since 15 Dec 2026");
  for (const [title, state] of [
    ["Bookbinder", "No longer active"],
    ["Conservator", "Closed"],
    ["Registrar", "No longer active"],
  ] as const) {
    await expect(card(title)).toContainText(state);
    await expect(card(title)).not.toContainText(/Recruiting again|null/);
  }
  // The original date stays a fact.
  await expect(card("Registrar").getByText(/^Posted \d+ days ago$/)).toBeVisible();
});
