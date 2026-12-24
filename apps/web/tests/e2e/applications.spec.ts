import { expect, test } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn, open } from "./helpers";

test.beforeEach(() => mock("reset"));

test("empty workspace explains how to start @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications");
  await expect(page.getByRole("heading", { name: "Track your first application" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Applications" }).first()).toHaveAttribute(
    "aria-current",
    "page",
  );
  await expectAccessible(page);
});

test("track a job, change status, schedule an interview and see the history @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await expect(page.getByText("Listing active")).toBeVisible();
  await expect(page.getByRole("link", { name: "Job on SCREED" })).toBeVisible();

  await page.getByLabel("Current status").selectOption("assessment");
  const history = page.getByRole("list", { name: "Application history" });
  await expect(history).toContainText("Applied → Assessment");

  await page.getByText("Schedule an interview").click();
  await page.getByLabel("Date and time *").fill("2030-03-04T10:30");
  await page.getByLabel("Type").selectOption("technical");
  await page.getByLabel("Preparation and questions").fill("System design practice");
  await page.getByRole("button", { name: "Add interview" }).click();
  await expect(page.getByRole("region", { name: "Interviews" })).toContainText("Technical");
  await expect(page.getByLabel("Current status")).toHaveValue("interview");
  await expect(history).toContainText("Interview scheduled");

  await page.getByLabel("Private notes").fill("Referred by Grace");
  await page.getByRole("button", { name: "Save details" }).click();
  await expect(history).toContainText("Notes updated");
  await expectAccessible(page);

  // The job page now shows the status instead of offering to track again.
  await page.goto(`/jobs/${jobId(1)}`);
  await expect(page.getByRole("link", { name: "Application: Interview" })).toBeVisible();

  await page.goto("/applications");
  await expect(page.getByRole("region", { name: "Coming up" })).toContainText("2030");
  const board = page.getByRole("list", { name: "Applications by status" });
  await expect(board.getByRole("heading", { name: /Interview \(1\)/ })).toBeVisible();
  await expectAccessible(page);
});

test("manual applications: duplicate warning, list view, filters and quick status", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/applications/new");
  await page.getByLabel("Company *").fill("Acme Ltd");
  await page.getByLabel("Job title *").fill("Data Engineer");
  await page.getByLabel("Source").fill("LinkedIn");
  await page.getByRole("button", { name: "Add application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);

  await page.goto("/applications/new");
  await page.getByLabel("Company *").fill("ACME ltd.");
  await page.getByLabel("Job title *").fill("data engineer");
  await page.getByRole("button", { name: "Add application" }).click();
  await expect(page.locator(".notice--warning")).toContainText("already track an application");
  await expect(page.getByRole("link", { name: "Open the existing one" })).toBeVisible();
  await page.getByRole("button", { name: /different application/ }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);

  await page.goto("/applications/new");
  await page.getByLabel("Company *").fill("Globex");
  await page.getByLabel("Job title *").fill("Designer");
  await page.getByRole("button", { name: "Add application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);

  await page.goto("/applications?view=list");
  const list = page.getByRole("list", { name: "Applications" });
  await expect(list.locator("> li")).toHaveCount(3);
  await page.getByLabel("Company or title").fill("globex");
  await open(page, "Filters");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(list.locator("> li")).toHaveCount(1);
  await page.getByLabel("Status of Designer at Globex").selectOption("rejected");
  await expect(page.getByText("Rejected 1")).toBeVisible();
  await page.getByRole("link", { name: "Clear" }).click();
  await expect(list.locator("> li")).toHaveCount(3); // clearing keeps the list view
});

test("convert a saved job, analytics withhold small-sample rates", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Save job" }).click();
  await expect(page.getByRole("button", { name: "Saved ✓" })).toBeVisible();
  await page.goto("/saved");
  await page.getByRole("button", { name: "Mark as applied" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await page.goto("/saved");
  await expect(page.getByRole("link", { name: "Application: Applied" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Saved ✓" })).toBeVisible(); // still saved

  await page.goto("/applications/analytics");
  await expect(page.getByRole("region", { name: "Interview rate" })).toContainText(
    "Not enough data",
  );
  await expect(page.getByRole("region", { name: "Interview rate" })).not.toContainText("%");
  await expectAccessible(page);
});

test("another user's application is not found", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications");
  const response = await page.goto("/applications/00000000-0000-4000-a000-000000000999");
  expect(response?.status()).toBe(404);
});

test("SCREED remembers an opened application link, and only that", async ({ page, context }) => {
  await context.route("https://jobs.example.com/**", (route) =>
    route.fulfill({ contentType: "text/html", body: "<title>Employer</title>" }),
  );
  const opened = () => mock("opened-links", { email: "ada@example.com" });
  await page.goto(`/jobs/${jobId(1)}`);
  const apply = page.getByRole("link", { name: /Apply on the original posting/ });
  const follow = async (button: "left" | "middle") => {
    const employer = context.waitForEvent("page");
    await apply.click({ button });
    await (await employer).close();
  };

  // Signed out: the link works and nothing is stored.
  await follow("left");
  expect(await opened()).toEqual([]);

  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.waitForLoadState("networkidle");
  await follow("left");
  await expect.poll(opened).toEqual([jobId(1)]);
  await follow("middle");
  await expect.poll(opened).toEqual([jobId(1), jobId(1)]);
  await page.goto("/applications");
  await expect(page.getByRole("heading", { name: "Track your first application" })).toBeVisible();

  // The way out never depends on SCREED being able to remember it.
  await page.goto(`/jobs/${jobId(1)}`);
  await page.route("**/api/proxy/me/application-links/**", (route) => route.abort());
  await follow("left");
});
