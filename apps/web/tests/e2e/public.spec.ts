import { expect, test } from "@playwright/test";

import { alert, expectAccessible, jobId, mock, open } from "./helpers";

test.beforeEach(() => mock("reset"));

test("landing page links to search and sign-up @mobile", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Find work that fits");
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute(
    "href",
    "http://localhost:3100",
  );
  await expectAccessible(page);
});

test("search lists jobs, filters by keyword and paginates with the API cursor", async ({
  page,
}) => {
  await page.goto("/jobs");
  await expect(page.getByRole("heading", { name: "Find jobs" })).toBeVisible();
  await expect(page.getByText("Showing 20 jobs.")).toBeVisible();
  // The closed job is not in search results.
  await expect(page.getByRole("link", { name: "Data Analyst" })).toHaveCount(0);
  await expectAccessible(page);

  await page
    .getByRole("navigation", { name: "Pagination" })
    .getByRole("link", { name: /Next/ })
    .click();
  await expect(page).toHaveURL(/cursor=o%3A20/);
  await expect(page.getByText(/\(later page\)/)).toBeVisible();
  await expect(page.getByText("End of results")).toBeVisible();

  // A source whose terms require credit is credited, with a link, on the card.
  await page.goto("/jobs");
  const credited = page.locator(".job-card", { hasText: "Frontend Engineer" });
  await expect(credited.getByRole("link", { name: "Example Board" })).toHaveAttribute(
    "href",
    "https://jobs.example.com",
  );

  await page.getByLabel("Keywords").fill("backend");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page).toHaveURL(/q=backend/);
  await expect(page.getByRole("link", { name: "Senior Backend Engineer" })).toBeVisible();
  await expect(page.getByText("Showing 1 job.")).toBeVisible();
});

test("work arrangement filter is sent to the API", async ({ page }) => {
  await page.goto("/jobs?work_mode=remote");
  await open(page, "Arrangement (1)");
  await expect(page.getByRole("checkbox", { name: "Remote" })).toBeChecked();
  const cards = page.locator(".job-list > li");
  await expect(cards.first()).toContainText("Remote");
});

test("links are followed only for a provider that requires it", async ({ page }) => {
  for (const [title, followed] of [
    ["DevOps Engineer", true],
    ["Senior Backend Engineer", false],
  ] as const) {
    await page.goto(`/jobs?q=${encodeURIComponent(title)}`);
    await page.locator("article h3").getByRole("link", { name: title }).first().click();
    const rel = await page.locator("#job-apply").getAttribute("rel");
    expect(rel?.includes("nofollow")).toBe(!followed);
  }
});

test("a vacancy that may be posted again says so", async ({ page }) => {
  await page.goto("/jobs?q=DevOps");
  await page.getByRole("link", { name: "DevOps Engineer" }).first().click();
  await expect(page.getByText(/until 3 Nov 2026\. This may be the same vacancy/)).toBeVisible();
});

test("no matching jobs shows an empty state with a way out", async ({ page }) => {
  await page.goto("/jobs?q=no-such-role-anywhere");
  await expect(page.getByRole("heading", { name: "No jobs match these filters" })).toBeVisible();
  await page.getByRole("link", { name: "Clear all filters" }).click();
  await expect(page).toHaveURL(/\/jobs$/);
});

test("an empty catalogue is explained, not filled with invented jobs", async ({ page }) => {
  await mock("mode", { mode: "empty" });
  await page.goto("/jobs?q=empty-catalogue-check");
  await expect(page.getByRole("heading", { name: /No jobs/ })).toBeVisible();
  await expect(page.locator(".job-list > li")).toHaveCount(0);
});

test("API failure shows an error state with retry", async ({ page }) => {
  await mock("mode", { mode: "error" });
  await page.goto("/jobs?q=error-state-check");
  const alert = page.locator("#main").getByRole("alert");
  await expect(alert).toBeVisible();
  await expect(alert.getByRole("button", { name: /Try again/ })).toBeVisible();
  await mock("mode", { mode: "normal" });
});

test("job details show API facts, an apply link and JobPosting JSON-LD for a genuine listing", async ({
  page,
}) => {
  await page.goto(`/jobs/${jobId(1)}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Senior Backend Engineer");
  await expect(page.getByText("NGN 1,200,000–1,800,000 / month")).toBeVisible();
  const apply = page.getByRole("link", { name: /Apply on the original posting/ });
  await expect(apply).toHaveAttribute("href", /^https:\/\//);
  await expect(apply).toHaveAttribute("rel", /noopener/);
  await expect(page.getByText("Synthetic test data")).toHaveCount(0);
  const jsonLd = JSON.parse(
    (await page.locator('script[type="application/ld+json"]').textContent()) ?? "{}",
  );
  expect(jsonLd["@type"]).toBe("JobPosting");
  expect(jsonLd.title).toBe("Senior Backend Engineer");
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute(
    "href",
    `http://localhost:3100/jobs/${jobId(1)}`,
  );
  await expectAccessible(page);

  await page.getByRole("link", { name: "Example Payments Ltd" }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Example Payments Ltd");
});

test("a remote job says who can apply", async ({ page }) => {
  await page.goto("/jobs");
  const card = page.locator(".job-card", { hasText: "Frontend Engineer" });
  await expect(card).toContainText("Only for candidates in Europe, Nigeria");
  await page.goto(`/jobs/${jobId(2)}`);
  await expect(page.getByText("Only for candidates in Europe, Nigeria").first()).toBeVisible();
});

test("synthetic listings are labelled and never get JSON-LD", async ({ page }) => {
  await page.goto(`/jobs/${jobId(2)}`);
  await expect(page.getByText("Synthetic test data — not a real job").first()).toBeVisible();
  await expect(page.locator('script[type="application/ld+json"]')).toHaveCount(0);
});

test("closed jobs stay viewable but are marked closed and get no JSON-LD", async ({ page }) => {
  await page.goto(`/jobs/${jobId(3)}`);
  await expect(page.getByText(/closed/i).first()).toBeVisible();
  await expect(page.locator('script[type="application/ld+json"]')).toHaveCount(0);
});

test("unknown job shows not found", async ({ page }) => {
  const response = await page.goto(`/jobs/${jobId(999)}`);
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Job not found" })).toBeVisible();
});

test("private pages are not indexable and redirect to sign-in", async ({ page, request }) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login\?next=%2Fdashboard/);
  const robots = await (await request.get("/robots.txt")).text();
  for (const path of ["/dashboard", "/account", "/api/", "/miniapp"])
    expect(robots).toContain(`Disallow: ${path}`);
  const proxied = await request.get("/api/proxy/me");
  expect(proxied.status()).toBe(401);
  expect(proxied.headers()["cache-control"]).toContain("no-store");
});

test("mobile navigation opens and closes @mobile", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const toggle = page.getByRole("button", { name: /Menu/ });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Find jobs" })
    .click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(page.getByRole("button", { name: /Menu/ })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  // No horizontal scrolling on a phone.
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
});

test("“Try again” loads a page that failed, once the server is back", async ({ page }) => {
  await page.goto("/jobs");
  await mock("mode", { mode: "error" });
  await page.goto(`/jobs/${jobId(1)}`);
  await expect(alert(page)).toBeVisible();
  await mock("mode", { mode: "normal" });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(alert(page)).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).not.toHaveText("Something went wrong");
});

test("a page that failed while offline loads by itself when the connection returns", async ({
  page,
  context,
}) => {
  await mock("mode", { mode: "error" });
  await page.goto(`/jobs/${jobId(1)}`);
  await expect(alert(page)).toBeVisible();
  await context.setOffline(true);
  await expect(page.getByText("No connection.")).toBeVisible();
  await mock("mode", { mode: "normal" });
  await context.setOffline(false);
  await expect(alert(page)).toBeHidden();
});

test("a shortened text says so and leads to the full advert", async ({ page }) => {
  await page.goto(`/jobs/${jobId(10)}`);
  await expect(page.getByText("This is only the start.")).toBeVisible();
  const full = page.getByRole("link", { name: "Read the full advert on Example Board" });
  await expect(full).toHaveAttribute("href", `https://jobs.example.com/apply/${jobId(10)}`);
  await page.goto(`/jobs/${jobId(1)}`);
  await expect(page.getByText("This is only the start.")).toHaveCount(0);
});

test("a search in Nigeria can go on at boards that SCREED may not list", async ({ page }) => {
  await page.goto("/jobs?country=NG&q=data%20analyst%20%26%20sales");
  const words = "data%20analyst%20%26%20sales";
  await expect(page.getByRole("link", { name: "Jobberman" })).toHaveAttribute(
    "href",
    `https://www.jobberman.com/jobs?q=${words}`,
  );
  await expect(page.getByRole("link", { name: "MyJobNigeria" })).toHaveAttribute(
    "href",
    `https://www.myjobnigeria.com/?s=${words}`,
  );
  await page.goto("/jobs?country=GB");
  await expect(page.getByRole("link", { name: "Jobberman" })).toHaveCount(0);
});
