import { expect, test } from "@playwright/test";

import { alert, expectAccessible, jobId, mock, signIn, open } from "./helpers";

test.beforeEach(() => mock("reset"));

test("empty preparation explains how to start @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/prep");
  await expect(page.getByRole("heading", { name: "Interview preparation" })).toBeVisible();
  await expect(page.getByText(/No preparation plans yet/i)).toBeVisible();
  await expectAccessible(page);
});

test("prepare from a job: grounded questions, checklist, STAR answer, practice @mobile", async ({
  page,
  isMobile,
}) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  if (isMobile) await open(page, "actions"); // behind the last button of the bar on phones
  await page.getByRole("button", { name: "Prepare for interview" }).click();
  await expect(page).toHaveURL(/\/prep\/[0-9a-f-]{36}$/);

  // Transparent, rule-based generation with reasons and evidence.
  await expect(page.getByText(/not by AI/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Key responsibilities" })).toBeVisible();
  const why = page.getByText("Why this question").first();
  await why.click();
  await expect(page.getByText("Suggested by rules").first()).toBeVisible();
  await expectAccessible(page);

  // Checklist: tick a suggestion and add a task of your own.
  const progress = page.getByLabel("Checklist progress");
  await expect(progress).toContainText("0 of 4");
  await page.getByRole("checkbox").first().click();
  await expect(progress).toContainText("1 of 4");
  await page.getByLabel("New task").fill("Research the team's product");
  await page.getByRole("button", { name: "Add task" }).click();
  await expect(progress).toContainText("1 of 5");

  // Write a STAR answer for the first question and link it back.
  await page.getByRole("link", { name: "Write a STAR answer" }).first().click();
  await expect(page).toHaveURL(/\/prep\/answers\/new\?plan=/);
  await page.getByLabel("Title *").fill("Migrating the billing service");
  await page.getByLabel("Situation").fill("Billing ran on an ageing monolith with weekly outages.");
  await page.getByLabel("Action").fill("We planned the work together.");
  await page.getByRole("button", { name: "Save draft" }).click();
  const notes = page.getByRole("region", { name: "Coaching notes" });
  await expect(notes).toContainText("Still to write");
  await expect(notes).toContainText("Say which steps you took");
  await expectAccessible(page);

  // Practice the plan, one question at a time.
  await page.goto("/prep");
  await page
    .getByRole("link", { name: /Software Engineer|Engineer/ })
    .first()
    .click();
  await page.getByRole("button", { name: "Start practice" }).click();
  await expect(page).toHaveURL(/\/prep\/practice\/[0-9a-f-]{36}$/);
  await page.getByLabel("Your answer").fill("Short answer.");
  await page.getByRole("button", { name: /Save and next|^Save$/ }).click();
  await expect(page.getByText("Response saved.")).toBeVisible();
  await page.getByRole("button", { name: "Finish session" }).click();
  await expect(page.getByText(/Finished/).first()).toBeVisible();
  await expectAccessible(page);
});

test("general practice works without a plan", async ({ page }) => {
  await signIn(page, "ada@example.com", "/prep/practice");
  await page.getByRole("button", { name: "Start practice" }).click();
  await expect(page).toHaveURL(/\/prep\/practice\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: /Practice: General practice/ })).toBeVisible();
  await expect(alert(page)).toHaveCount(0);
});

test("another user's plan is not found", async ({ page }) => {
  await signIn(page, "ada@example.com", "/prep");
  const response = await page.goto("/prep/00000000-0000-4000-9a00-000000000999");
  expect(response?.status()).toBe(404);
});

test("strengths and gaps, points, questions for them and sourced research @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await page.getByRole("button", { name: /Prepare|preparation plan/i }).click();
  await expect(page).toHaveURL(/\/prep\/[0-9a-f-]{36}$/);
  const fit = page.getByRole("group", { name: "Your fit for this role" });
  // Nothing is in the profile yet, so nothing may be called a strength.
  await expect(fit).toContainText("0 you can show");
  await expect(fit).toContainText("Not in your profile");
  await expect(page.getByText("Do first", { exact: true }).first()).toBeVisible();

  const bring = page.getByRole("region", { name: "What to say and ask" });
  await bring.getByText(/^Suggestions/).click();
  const offered = bring.getByRole("list", { name: "Suggestions: Questions to ask them" });
  await offered.getByRole("button", { name: /^Keep/ }).click();
  await expect(
    bring.getByRole("list", { name: "Questions to ask them", exact: true }),
  ).toContainText("first three months");

  // Research without a source is refused, and what was typed stays.
  await bring.getByText("Add something you found").click();
  const add = bring.getByRole("form", { name: "Add something you found" });
  await add.getByLabel("What you found").fill("They opened an office in Abuja");
  await add.getByRole("button", { name: "Save" }).click();
  await expect(alert(page)).toContainText("Say where you found it");
  await expect(add.getByLabel("What you found")).toHaveValue("They opened an office in Abuja");
  await add.getByLabel("Where you found it").fill("Company blog");
  await expectAccessible(page);
  await add.getByRole("button", { name: "Save" }).click();
  const research = bring.getByRole("list", { name: "Research", exact: true });
  await expect(research).toContainText("Company blog");
  await research.getByText("Edit").click();
  await research.getByRole("button", { name: "Delete" }).click();
  await expect(research).toHaveCount(0);
});

test("without a job description the user is asked for one, not given requirements", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/applications/new");
  await page.getByLabel("Company *").fill("Initech");
  await page.getByLabel("Job title *").fill("Analyst");
  await page.getByRole("button", { name: "Add application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await page.getByRole("button", { name: /Prepare|preparation plan/i }).click();
  await expect(page).toHaveURL(/\/prep\/[0-9a-f-]{36}$/);
  const listing = page.getByRole("group", { name: "The job description" });
  await expect(listing).toContainText("no job description");
  await expect(page.getByRole("group", { name: "Your fit for this role" })).toHaveCount(0);
  await expectAccessible(page);
  await listing.getByRole("link", { name: "Add the job description" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}#vacancy$/);
});
