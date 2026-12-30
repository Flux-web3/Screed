import { expect, test, type Page } from "@playwright/test";

import { ADMIN_TOKEN } from "../mock-api/fixtures.mjs";
import { alert, expectAccessible, mock } from "./helpers";

async function signInOperator(page: Page, token = ADMIN_TOKEN) {
  await page.goto("/admin/login");
  await page.getByLabel("Admin token").fill(token);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test.beforeEach(async () => {
  await mock("reset");
});

test("console pages require an operator sign-in", async ({ page }) => {
  for (const path of [
    "/admin",
    "/admin/sources",
    "/admin/catalogue",
    "/admin/coverage",
    "/admin/runs",
    "/admin/duplicates",
    "/admin/reports",
  ]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/admin\/login$/);
  }
});

test("a wrong token is refused and nothing is stored", async ({ page, context }) => {
  await signInOperator(page, "definitely-not-the-admin-token");
  await expect(alert(page)).toContainText("not accepted");
  const cookies = await context.cookies();
  expect(cookies.find((c) => c.name === "screed_admin")).toBeUndefined();
});

test("operator cookie is HttpOnly, Strict and scoped to /admin", async ({ page, context }) => {
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  const cookie = (await context.cookies()).find((c) => c.name === "screed_admin");
  expect(cookie).toBeDefined();
  expect(cookie!.httpOnly).toBe(true);
  expect(cookie!.sameSite).toBe("Strict");
  expect(cookie!.path).toBe("/admin");
  // Page JavaScript never sees it.
  expect(await page.evaluate(() => document.cookie)).not.toContain("screed_admin");
});

test("source readiness shows blockers, filters and pages", async ({ page }) => {
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  await expect(page.getByRole("heading", { name: "Source readiness", level: 1 })).toBeVisible();
  const adzuna = page.locator('[data-source="adzuna-za"]');
  await expect(adzuna).toContainText("awaiting approval");
  await expect(adzuna).toContainText("credentials_missing");
  await expect(page.getByText("30 sources")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("link", { name: "Next" }).click();
  await expect(page).toHaveURL(/offset=25/);
  await expect(page.locator(".admin-source")).toHaveCount(5);

  await page.goto("/admin/sources");
  await page.getByLabel("Readiness").selectOption("synthetic_fixture");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page).toHaveURL(/state=synthetic_fixture/);
  await expect(page.locator(".admin-source")).toHaveCount(1);
  await expect(page.locator('[data-source="fixture_board_a"]')).toBeVisible();
});

test("source catalogue shows permission, status and import counts", async ({ page }) => {
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  await page.getByRole("link", { name: "Source catalogue" }).click();
  await expect(page.getByRole("heading", { name: "Source catalogue", level: 1 })).toBeVisible();
  const jobicy = page.locator('[data-source="jobicy"]');
  await expect(jobicy).toContainText("8. Verified in production");
  for (const count of ["1590", "1563", "12", "3", "41"]) {
    await expect(jobicy.getByRole("cell", { name: count, exact: true })).toBeVisible();
  }
  await expectAccessible(page);

  await page.getByLabel("Permission").selectOption("prohibited");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page).toHaveURL(/permission=prohibited/);
  await expect(page.locator(".admin-source")).toHaveCount(1);
  await expect(page.locator('[data-source="jobberman"]')).toContainText(
    "Terms forbid automated copying",
  );
});

test("coverage says 'not yet measurable' instead of showing zeros", async ({ page }) => {
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  await page.goto("/admin/coverage");
  const notice = page.getByTestId("coverage-not-measurable");
  await expect(notice).toContainText("Coverage is not yet measurable");
  await expect(notice).toContainText("24 fixture-source listing(s)");
  await expect(page.getByTestId("coverage-report")).toHaveCount(0);
  await expect(page.getByTestId("quality-report")).toContainText("invalid url");
  await expectAccessible(page);
});

test("measured coverage keeps unknown geography separate", async ({ page }) => {
  await mock("coverage-measurable", { value: true });
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  await page.goto("/admin/coverage");
  const report = page.getByTestId("coverage-report");
  await expect(report).toContainText("Jobs (distinct)");
  const countries = page.getByRole("table", { name: /Countries/ });
  await expect(countries.getByRole("row", { name: /Unknown 2 3/ })).toBeVisible();
  await expect(countries).toContainText("GH");
  await expect(report).toContainText("lever-acme has stored listings but no successful run");
  await expect(report).toContainText("50.0%");
  const markets = page.getByRole("table", { name: /Market segments/ });
  await expect(markets.getByRole("row", { name: /^nigeria 6 25.0%$/i })).toBeVisible();
  await expect(report).toContainText("no live global remote jobs in scope");
});

test("duplicate review shows evidence and records a merge decision", async ({ page }) => {
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  await page.goto("/admin/duplicates");
  const pair = page.getByTestId("duplicate-pair");
  await expect(pair).toHaveCount(1);
  await expect(pair).toContainText("same city");
  await expect(pair).toContainText("Description similarity 91%");
  await expect(pair).toContainText("greenhouse-acme");
  await expect(pair.getByLabel("Keep (canonical)")).toHaveValue(
    "00000000-0000-4000-a000-0000000000d1",
  );
  await expectAccessible(page);
  // A decision needs the operator's name.
  await pair.getByRole("button", { name: "Merge" }).click();
  await expect(page.getByTestId("duplicate-pair")).toHaveCount(1);
  await pair.getByLabel("Your name").fill("Ops On Call");
  await pair.getByRole("button", { name: "Merge" }).click();
  await expect(page.getByRole("status")).toContainText("Merged");
  await expect(page.getByTestId("duplicate-pair")).toHaveCount(0);
  await page.goto("/admin/duplicates?status=merged");
  await expect(page.getByTestId("duplicate-pair")).toContainText("merged by admin:Ops On Call");
});

test("runs page lists failures and paginates", async ({ page }) => {
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  await page.goto("/admin/runs?status=failed");
  await expect(page.locator("tbody tr")).toHaveCount(3);
  await expect(page.locator("tbody")).toContainText("upstream error");
  await page.goto("/admin/runs");
  await expect(page.locator("tbody tr")).toHaveCount(25);
  await page.getByRole("link", { name: "Next" }).click();
  await expect(page.locator("tbody tr")).toHaveCount(5);
});

test("sign out clears the operator session", async ({ page, context }) => {
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  await page.getByRole("button", { name: "Sign out of console" }).click();
  await page.waitForURL("**/admin/login");
  expect((await context.cookies()).find((c) => c.name === "screed_admin")).toBeUndefined();
  await page.goto("/admin/sources");
  await expect(page).toHaveURL(/\/admin\/login$/);
});

test("admin diagnostics are never reachable through the public proxy or pages", async ({
  page,
  request,
}) => {
  for (const path of [
    "admin/coverage",
    "admin/sources/readiness",
    "admin/sources/catalogue",
    "admin/runs",
  ]) {
    expect((await request.get(`/api/proxy/${path}`)).status()).toBe(404);
  }
  const session = await request.post("/admin/session", {
    data: { token: ADMIN_TOKEN },
    headers: { Origin: "https://evil.example", "X-Screed-CSRF": "1" },
  });
  expect(session.status()).toBe(403);
  for (const path of ["/", "/jobs", "/miniapp"]) {
    await page.goto(path);
    await expect(page.locator('a[href^="/admin"]')).toHaveCount(0);
  }
  const robots = await (await request.get("/robots.txt")).text();
  expect(robots).toContain("Disallow: /admin");
});

test("reported jobs are decided in the console; sign-ins and limits are counts", async ({
  page,
}) => {
  await signInOperator(page);
  await page.waitForURL("**/admin/sources");
  await page.getByRole("link", { name: "Reports and limits" }).click();
  const jobs = page.getByRole("table", { name: /Jobs that users reported/ });
  await expect(jobs).toContainText("Backend Engineer");
  await expect(page.getByRole("row", { name: /Failed sign-ins/ })).toContainText("17");
  await expectAccessible(page);
  // Taking a job down needs a name.
  await jobs.getByLabel("Decision").selectOption("withdrawn");
  await jobs.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("status")).toContainText("enter your name");
  await jobs.getByLabel("Decision").selectOption("withdrawn");
  await jobs.getByLabel("Your name").fill("Test Operator");
  await jobs.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("status")).toContainText("taken down");
  await expect(jobs).toContainText("No open reports.");
});
