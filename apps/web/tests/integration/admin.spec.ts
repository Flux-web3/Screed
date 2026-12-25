/**
 * Operator console against the real API and database. The seeded catalogue is
 * synthetic fixture data only, so real coverage must be "not yet measurable":
 * fixtures never count as market coverage.
 */
import { expect, test, type Page } from "@playwright/test";

import { API_PORT, INTEGRATION_API_ENV } from "../../playwright.integration.config";

const API = `http://127.0.0.1:${API_PORT}`;
const TOKEN = INTEGRATION_API_ENV.ADMIN_API_TOKEN;

async function signInOperator(page: Page, token: string) {
  await page.goto("/admin/login");
  await page.getByLabel("Admin token").fill(token);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("operator console reads real readiness and coverage; fixtures are not coverage", async ({
  page,
}) => {
  await signInOperator(page, "integration-wrong-token-0000000");
  await expect(page.locator("#main").getByRole("alert")).toContainText("not accepted");

  await signInOperator(page, TOKEN);
  await page.waitForURL("**/admin/sources");
  // The list is paged; the provider filter brings a source up wherever it stands.
  await page.goto("/admin/sources?family=jobicy");
  const jobicy = page.locator('[data-source="jobicy"]');
  // Approved in code (D-068), but off until an operator enables it.
  await expect(jobicy).toContainText("approved disabled");
  await expect(jobicy).toContainText("not runnable");
  await expect(jobicy).toContainText("source_disabled");
  await page.goto("/admin/sources?family=fixture");
  await expect(page.locator('[data-source="fixture_board_a"]')).toContainText("synthetic fixture");

  await page.goto("/admin/catalogue?category=africa");
  await expect(page.locator('[data-source="jobberman"]')).toContainText(
    "Terms forbid automated copying",
  );

  await page.goto("/admin/coverage");
  await expect(page.getByTestId("coverage-not-measurable")).toContainText(
    "Coverage is not yet measurable",
  );
  await expect(page.getByTestId("coverage-report")).toHaveCount(0);
  await expect(page.locator("#main")).not.toContainText(TOKEN);

  await page.goto("/admin/runs?status=succeeded");
  await expect(page.locator("tbody")).toContainText("fixture_board_a");
});

test("the real API keeps admin diagnostics behind the admin token", async ({ request }) => {
  for (const path of ["sources/readiness", "sources/catalogue", "coverage", "coverage/quality"]) {
    expect((await request.get(`${API}/v1/admin/${path}`)).status()).toBe(401);
    expect((await request.get(`/api/proxy/admin/${path}`)).status()).toBe(404);
  }
  const coverage = await request.get(`${API}/v1/admin/coverage`, {
    headers: { Authorization: `Bearer ${TOKEN}` },
  });
  const body = await coverage.json();
  expect(body.measurable).toBe(false);
  expect(body.totals).toBeNull();
  expect(body.scope.excluded_listings.fixture_source_listings).toBeGreaterThan(0);
});
