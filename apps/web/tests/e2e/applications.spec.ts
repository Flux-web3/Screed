import { expect, test } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn, open, unfold } from "./helpers";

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

  await unfold(page, "History", "Details and notes");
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

test("interviews and follow-ups have pages of their own @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications/interviews");
  await expect(page.getByRole("heading", { name: "No interviews to come" })).toBeVisible();
  await expectAccessible(page);
  await page.goto("/applications/follow-ups");
  await expect(page.getByRole("heading", { name: "No follow-ups planned" })).toBeVisible();
  await expectAccessible(page);

  const app = await page.evaluate(async () => {
    const send = async (path: string, body: unknown) =>
      (
        await fetch(`/api/proxy/me/applications${path}`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "x-screed-csrf": "1" },
          body: JSON.stringify(body),
        })
      ).json();
    const day = 86_400_000;
    const at = (days: number) => new Date(Date.now() + days * day).toISOString();
    const app = await send("", {
      company_name: "Globex",
      job_title: "Designer",
      next_follow_up_at: at(-2),
    });
    await send(`/${app.id}/interviews`, {
      scheduled_at: at(9),
      kind: "phone",
      duration_minutes: 30,
    });
    await send(`/${app.id}/interviews`, { scheduled_at: at(3), kind: "video" });
    return app.id as string;
  });
  await page.goto("/applications/interviews");
  const interviews = page.getByRole("list", { name: "Interviews to come" }).getByRole("listitem");
  await expect(interviews).toHaveCount(2);
  await expect(interviews.first()).toContainText("video"); // the next one first
  await expect(interviews.last()).toContainText("phone, 30 minutes");
  await expectAccessible(page);
  await page.goto("/applications/follow-ups");
  await expect(page.getByRole("region", { name: "Overdue" })).toContainText("Overdue since");
  await expectAccessible(page);
  await page.getByRole("link", { name: "Designer, Globex" }).click();
  await page.waitForURL(`**/applications/${app}`);
});

test("an interview can be moved, corrected and put back @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await page.getByText("Schedule an interview").click();
  await page.getByLabel("Date and time *").fill("2030-03-04T10:30");
  await page.getByLabel("Interviewer").fill("Grace");
  await page.getByRole("button", { name: "Add interview" }).click();
  const list = page.getByRole("region", { name: "Interviews" }).getByRole("listitem");
  await expect(list).toHaveCount(1);

  await list.getByText("Change this interview").click();
  await expect(list.getByLabel("Date and time *")).toHaveValue("2030-03-04T10:30");
  await list.getByLabel("Date and time *").fill("2030-04-05T09:15");
  await list.getByLabel("Type").selectOption("onsite");
  await list.getByLabel("Interviewer").fill("Grace Hopper");
  await expectAccessible(page);
  await list.getByRole("button", { name: "Save changes" }).click();
  await expect(list).toContainText("On-site");
  await expect(list).toContainText("5 Apr 2030, 09:15");
  await expect(list).toContainText("with Grace Hopper");

  await list.getByRole("button", { name: "Cancel interview" }).click();
  await expect(list).toContainText("Cancelled");
  await list.getByRole("button", { name: "Mark as scheduled again" }).click();
  await expect(list).toContainText("Scheduled");

  // A closed application has nothing coming up.
  await page.getByLabel("Current status").selectOption("rejected");
  await expect(page.getByLabel("Current status")).toHaveValue("rejected");
  await page.goto("/applications/interviews");
  await expect(page.getByRole("heading", { name: "No interviews to come" })).toBeVisible();
});

test("the calendar shows a month of dates in the reader's time zone @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  const url = page.url();
  await page.getByText("Schedule an interview").click();
  await page.getByLabel("Date and time *").fill("2030-03-04T10:30");
  await page.getByLabel("Type").selectOption("assessment");
  await page.getByRole("button", { name: "Add interview" }).click();
  await expect(page.getByRole("region", { name: "What is next" })).toContainText(
    "Assessment interview, ",
  );
  await unfold(page, "Follow-up");
  await page.getByLabel("Next follow-up").fill("2030-03-31T23:30");
  await page.getByRole("button", { name: "Save follow-up" }).click();
  await expect(page.getByRole("region", { name: "What is next" })).toContainText("Follow up");

  await page.goto("/applications/calendar");
  await expect(page.getByText(/Nothing in /)).toBeVisible();
  await page.goto("/applications/calendar?month=2030-03");
  await expect(page.getByRole("heading", { name: "March 2030" })).toBeVisible();
  const entries = page.getByRole("region", { name: "Entries this month" });
  await expect(entries).toContainText("Monday, 4 Mar 2030");
  await expect(entries).toContainText("10:30");
  await expect(entries.getByRole("link", { name: /^Assessment: / })).toBeVisible();
  await expect(entries).toContainText("Sunday, 31 Mar 2030");
  await expect(entries).toContainText("23:30");
  await expect(page.getByRole("link", { name: "4 Mar 2030, 1 entry" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Next month" }).click();
  await expect(page.getByRole("heading", { name: "April 2030" })).toBeVisible();
  await expect(entries).toContainText("Nothing in April 2030");
  await page.getByRole("button", { name: "Previous month" }).click();
  await entries.getByRole("link", { name: /^Assessment: / }).click();
  await expect(page).toHaveURL(url);
});
