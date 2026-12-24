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

  // Tracking a job does not say it was applied to: the user records that.
  const status = page.getByLabel("Current status");
  await expect(status).toHaveValue("preparing");
  await page.getByRole("button", { name: "I applied" }).click();
  await expect(status).toHaveValue("applied");
  await status.selectOption("assessment");
  const history = page.getByRole("list", { name: "Application history" });
  await expect(history).toContainText("Preparing → Applied");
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

test("convert a saved job, analytics withhold small-sample rates @mobile", async ({ page }) => {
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
  const stages = page.getByRole("region", { name: "Time in each stage" });
  await expect(stages.getByRole("row", { name: /Applied/ })).toContainText("6.5 days (3 finished)");
  await expect(stages.getByRole("row", { name: /Applied/ })).toContainText("1, longest 21 days");
  const sources = page.getByRole("region", { name: "By source" });
  await expect(sources.getByRole("row", { name: /SCREED/ })).toContainText("0 of 1");
  await expect(sources).not.toContainText("%"); // one application proves nothing
  await expect(page.getByRole("region", { name: "By how you applied" })).toContainText(
    "Not stated",
  );
  await expectAccessible(page);
});

test("prepare, apply, be rejected, archive and apply again @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  const first = page.url();
  const header = page.locator(".job-hero");
  const history = page.getByRole("list", { name: "Application history" });
  await expect(header).toContainText("Not sent");
  await expect(
    page.getByRole("list", { name: "Application stages" }).getByRole("listitem"),
  ).toHaveCount(6);
  await expectAccessible(page);

  await page.goto("/applications/analytics");
  await expect(page.getByText("No applications in this range yet")).toBeVisible();

  await page.goto(first);
  const record = page.getByRole("form", { name: "Record that you applied" });
  await record.getByLabel("Date you applied").fill("2026-12-01");
  await record.getByLabel("How you applied").selectOption("company_site");
  await record.getByLabel("Confirmation reference").fill("REF-7");
  await record.getByRole("button", { name: "I applied" }).click();
  await expect(header).toContainText("Applied 1 Dec 2026, company website, reference REF-7");

  await page.getByText("Change it with a note or an earlier date").click();
  const change = page.getByRole("form", { name: "Change status" });
  await change.getByLabel("New status").selectOption("rejected");
  await change.getByLabel("Day it happened").fill("2026-12-10");
  await change.getByLabel("Note about this change").fill("They hired internally");
  await expectAccessible(page);
  await change.getByRole("button", { name: "Save change" }).click();
  await expect(history).toContainText("They hired internally");
  await expect(history).toContainText("On 10 Dec 2026, recorded");

  await page.getByRole("button", { name: "Archive", exact: true }).click();
  await expect(page.getByRole("heading", { name: "This application is archived" })).toBeVisible();
  await expect(page.getByLabel("Current status")).toBeDisabled();
  await expect(page.getByRole("button", { name: "Save details" })).toBeDisabled();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Apply again" }).click();
  await expect(page).not.toHaveURL(first);
  await expect(page.getByLabel("Current status")).toHaveValue("preparing");
  const others = page.getByRole("region", { name: "Other attempts at this job" });
  await expect(others.getByRole("link")).toHaveText("Rejected (archived), applied 1 Dec 2026");

  await page.goto("/applications?view=list");
  await expect(page.getByRole("list", { name: "Applications" }).locator("> li")).toHaveCount(1);
  await page.getByRole("link", { name: "Archived 1" }).click();
  await expect(page.getByRole("list", { name: "Applications" })).toContainText("1 Dec 2026");
  await expectAccessible(page);
  await page.goto(first);
  await expect(page.getByRole("link", { name: "Open your current attempt" })).toBeVisible();
  await page.getByRole("button", { name: "Restore" }).click();
  await expect(page.getByRole("heading", { name: "This application is closed" })).toBeVisible();
});

test("a job found elsewhere can be tracked before applying", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications/new");
  await page.getByLabel("Company *").fill("Initech");
  await page.getByLabel("Job title *").fill("Analyst");
  await expect(page.getByLabel("Application date")).toBeVisible();
  await page.getByLabel("Status").selectOption("interested");
  await expect(page.getByLabel("Application date")).toHaveCount(0);
  await expect(page.getByLabel("How you applied")).toHaveCount(0);
  await page.getByRole("button", { name: "Add application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await expect(page.locator(".job-hero")).toContainText("Not sent");
  // On the board it is moved to Applied like any other card, and gets a date.
  await page.goto("/applications");
  await page.getByLabel("Status of Analyst at Initech").selectOption("applied");
  await expect(page.getByText("Analyst moved to Applied.")).toBeVisible();
  await page.goto("/applications?view=list");
  await expect(page.locator(".app-card")).toContainText(/Applied \d/);
});

test("record a follow-up, then reschedule the interview @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await page.getByRole("button", { name: "I applied" }).click();
  await expect(page.getByLabel("Current status")).toHaveValue("applied");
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
  await expect(history).toContainText("Interview moved");
  await expect(history).toContainText("It was planned for Mon, 4 Mar 2030, 10:30");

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
