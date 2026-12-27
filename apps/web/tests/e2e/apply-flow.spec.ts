import { expect, test } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn } from "./helpers";

const ADA = "ada@example.com";
const JOB = `/jobs/${jobId(1)}`;

test.beforeEach(async ({ context }) => {
  await mock("reset");
  await context.route(/example\.(com|test|org)/, (route) => route.fulfill({ body: "advert" }));
});

test("applying needs a finished profile, and leads back to the job @mobile", async ({ page }) => {
  await signIn(page, ADA, JOB);
  const panel = page.getByRole("region", { name: "Finish your profile to apply" });
  await expect(panel).toContainText("1 of 5 steps are done");
  await expect(page.locator("#job-apply")).toHaveAttribute("href", `/onboarding?job=${jobId(1)}`);
  await expectAccessible(page);
  await page.locator("#job-apply").click();
  await expect(page).toHaveURL(`/onboarding?job=${jobId(1)}`);
  await expect(page.getByText("Finish your profile to apply for the job you opened")).toBeVisible();
  // The job is kept from step to step.
  await page.getByRole("link", { name: "Skip for now" }).click();
  await expect(page).toHaveURL(new RegExp(`step=\\w+&job=${jobId(1)}`));
  await expect(page.getByRole("link", { name: "Back to the job" })).toHaveAttribute("href", JOB);

  await mock("finish-profile", { email: ADA });
  await page.reload();
  await expect(page.getByText("Your profile is ready.")).toBeVisible();
  await page.locator("#setup-next").click();
  await expect(page).toHaveURL(JOB);
  await expect(page.locator("#job-apply")).toHaveAttribute("target", "_blank");
});

test("an address with something else than a job in it is ignored", async ({ page }) => {
  await signIn(page, ADA, "/onboarding");
  await page.goto("/onboarding?job=//evil.example");
  await expect(page.getByRole("link", { name: "Finish later" })).toHaveAttribute(
    "href",
    "/dashboard",
  );
});

test("documents are made on the job page, before applying @mobile", async ({ page }) => {
  await mock("finish-profile", { email: ADA });
  await signIn(page, ADA, JOB);
  const panel = page.getByRole("region", { name: "Resume and cover letter for this job" });
  await panel.getByRole("button", { name: "Create resume and cover letter" }).click();
  await expect(panel.getByRole("link", { name: "Open resume" })).toBeVisible();
  await expect(panel.getByRole("link", { name: "Open cover letter" })).toBeVisible();
  await expect(panel.getByText("Did you apply?")).toBeVisible();
  await expectAccessible(page);
  await panel.getByRole("link", { name: "Open resume" }).click();
  await expect(page).toHaveURL(/\/documents\//);
});

test("going to the advert tracks the job; the user says whether they applied @mobile", async ({
  page,
  context,
}) => {
  await mock("finish-profile", { email: ADA });
  await signIn(page, ADA, JOB);
  const opened = context.waitForEvent("page");
  await page.locator("#job-apply").click();
  await (await opened).close();
  const panel = page.getByRole("region", { name: "Resume and cover letter for this job" });
  await expect(panel.getByText("Did you apply?")).toBeVisible();
  await expect(page.getByRole("link", { name: /To apply/ })).toBeVisible();

  await panel.getByRole("button", { name: "Not yet" }).click();
  await expect(panel.getByText("Did you apply?")).toHaveCount(0);
  await page.goto("/applications?view=list");
  await expect(page.getByRole("combobox", { name: /^Status of/ })).toHaveValue("started");
  await expect(page.getByText(/Opened \d/)).toBeVisible();
  await expectAccessible(page);
  await expect.poll(async () => (await mock("reviewed", { email: ADA })).times).toBeGreaterThan(0);

  await page.goto(JOB);
  await panel.getByRole("button", { name: "Yes, I applied" }).click();
  await expect(page.getByRole("link", { name: /Applied/ })).toBeVisible();
  await expect(panel.getByText("Did you apply?")).toHaveCount(0);
});

test("giving up before applying never shows as applied", async ({ page }) => {
  await mock("finish-profile", { email: ADA });
  await signIn(page, ADA, JOB);
  await page.getByRole("button", { name: "Create resume and cover letter" }).click();
  await expect(page.getByText("Did you apply?")).toBeVisible();
  await page.goto("/applications?view=list");
  await page.getByRole("combobox", { name: /^Status of/ }).selectOption("withdrawn");
  await expect(page.getByRole("combobox", { name: /^Status of/ })).toHaveValue("withdrawn");
  await page.reload();
  await expect(page.getByText(/Opened \d/)).toBeVisible();
  await expect(page.getByText(/Applied \d/)).toHaveCount(0);
});

test("the pipeline with applications still to be sent fits every width @mobile", async ({
  page,
}) => {
  await mock("finish-profile", { email: ADA });
  await signIn(page, ADA, JOB);
  await page.getByRole("button", { name: "Create resume and cover letter" }).click();
  await expect(page.getByText("Did you apply?")).toBeVisible();
  for (const width of [320, 390, 700, 1000, 1400]) {
    await page.setViewportSize({ width, height: 800 });
    for (const path of ["/dashboard", "/applications", JOB]) {
      await page.goto(path);
      await page.locator("h1").waitFor();
      const wide = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(wide, `${path} at ${width}`).toBeLessThanOrEqual(0);
    }
  }
});

test("a job is shared with a link that opens SCREED in Telegram @mobile", async ({ page }) => {
  await page.addInitScript(() => {
    const w = window as unknown as { __shared: unknown[] };
    w.__shared = [];
    Object.defineProperty(navigator, "share", {
      configurable: true,
      value: async (data: unknown) => void w.__shared.push(data),
    });
  });
  await signIn(page, ADA, JOB);
  await page.getByRole("button", { name: "Share" }).click();
  const [shared] = await page.evaluate(
    () => (window as unknown as { __shared: { url: string; text: string }[] }).__shared,
  );
  expect(shared!.url).toMatch(new RegExp(`^https://t\\.me/\\w+\\?start=job_${jobId(1)}$`));
  expect(shared!.text).toContain(" at ");
  expect(JSON.stringify(shared)).not.toContain("ada");
});

test("without a share sheet the link is copied", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.addInitScript(() =>
    Object.defineProperty(navigator, "share", { configurable: true, value: undefined }),
  );
  await page.goto(JOB); // a visitor can share as well
  await page.getByRole("button", { name: "Share" }).click();
  await expect(page.getByText("Link copied")).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain(`job_${jobId(1)}`);
});
