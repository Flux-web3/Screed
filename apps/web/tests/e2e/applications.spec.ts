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

test("record a follow-up, then reschedule the interview @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  const next = page.getByRole("region", { name: "What is next" });
  const history = page.getByRole("list", { name: "Application history" });
  await expect(next.getByRole("button", { name: "I followed up" })).toHaveCount(0);

  await page.getByLabel("Next follow-up").fill("2030-03-01T09:00");
  await page.getByLabel("Reminder note").fill("Ask about the timeline");
  await page.getByRole("button", { name: "Save follow-up" }).click();
  await expect(next).toContainText("Ask about the timeline");
  await expectAccessible(page);
  await next.getByLabel("How you followed up").selectOption("phone");
  await next.getByRole("button", { name: "I followed up" }).click();
  await expect(history).toContainText("Followed up by phone");
  await expect(next).toContainText("Nothing is scheduled");
  await expect(page.getByLabel("Next follow-up")).toHaveValue("");

  await page.getByText("Schedule an interview").click();
  await page.getByLabel("Date and time *").fill("2030-03-04T10:30");
  await page.getByRole("button", { name: "Add interview" }).click();
  const interviews = page.getByRole("region", { name: "Interviews" });
  await interviews.getByText("Reschedule or edit").click();
  const edit = page.getByRole("form", { name: "Edit interview" });
  await expect(edit.getByLabel("Date and time *")).toHaveValue("2030-03-04T10:30");
  await edit.getByLabel("Date and time *").fill("2030-03-06T15:00");
  await edit.getByLabel("Interviewer").fill("Grace");
  await expectAccessible(page);
  await edit.getByRole("button", { name: "Save interview" }).click();
  await expect(edit).toHaveCount(0);
  await expect(interviews).toContainText("with Grace");
  await expect(interviews).toContainText("15:00");
  await expect(history).toContainText("Interview updated");

  await interviews.getByRole("button", { name: "Mark completed" }).click();
  await expect(history).toContainText("Interview completed");
  await interviews.getByText("Edit or add notes").click();
  await edit.getByLabel("Notes").fill("They asked about scaling");
  await edit.getByRole("button", { name: "Save interview" }).click();
  await expect(interviews).toContainText("They asked about scaling");
});

test("another user's application is not found", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications");
  const response = await page.goto("/applications/00000000-0000-4000-a000-000000000999");
  expect(response?.status()).toBe(404);
});
