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
  // From the top: a checkbox scrolled half under the sticky tabs measures too small.
  await page.evaluate(() => scrollTo(0, 0));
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
