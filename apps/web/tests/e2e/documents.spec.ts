import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn, unfold } from "./helpers";

test.beforeEach(() => mock("reset"));

/** Same-origin call through the BFF, as the app's own forms make it. */
function proxy(page: Page, path: string, body: unknown) {
  return page.evaluate(
    async ({ path, body }) => {
      const r = await fetch(`/api/proxy/${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
        body: JSON.stringify(body),
      });
      return r.status;
    },
    { path, body },
  );
}

async function seedProfile(page: Page) {
  expect(
    await proxy(page, "me/profile/experience", {
      title: "Software Engineer",
      company: "Example Ltd",
      achievements: ["Built the billing API", "Mentored two engineers"],
    }),
  ).toBe(201);
}

test("empty documents workspace explains how to start @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/documents");
  await expect(page.getByRole("heading", { name: "Documents", level: 1 })).toBeVisible();
  await expect(page.getByText(/No documents yet/)).toBeVisible();
  await expect(page.getByText(/only when you ask for it/)).toBeVisible();
  await expectAccessible(page);
});

test("tailored resume for an application: sources, edits, checks, versions, submission @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await seedProfile(page);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  const appUrl = page.url();
  await page.getByRole("button", { name: "Create tailored resume" }).click();
  await expect(page).toHaveURL(/\/documents\/[0-9a-f-]{36}$/);

  await unfold(page, "Resume content", "Changes from your profile", "Version history");
  await expect(page.getByText(/not by AI/)).toBeVisible();
  const first = page.getByRole("textbox", {
    name: /Experience, Software Engineer — Example Ltd, line 1/,
  });
  await expect(first).toHaveValue("Built the billing API");
  await expect(page.getByText("From your experience").first()).toBeVisible();
  await expectAccessible(page);

  // Edit a line with a figure the profile does not have, and add a line.
  await first.fill("Built the billing API, cutting costs by 40%");
  await page.getByRole("button", { name: "Add a line to Software Engineer — Example Ltd" }).click();
  await page
    .getByRole("textbox", { name: /Software Engineer — Example Ltd, line 3/ })
    .fill("Ran the weekly release");
  // The preview follows what is typed, before anything is saved.
  const preview = page.getByRole("region", { name: "Preview" });
  await expect(preview).toContainText("Ran the weekly release");
  await page.getByLabel("Version note (optional)").fill("Tailored");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByRole("status")).toContainText("Saved as a new version.");
  const checks = page.getByRole("region", { name: "Check before you send" });
  await expect(checks).toContainText("Figures not in your profile: 40%");
  await expect(page.getByText("Supplied by you", { exact: true })).toBeVisible();
  await expect(page.getByText(/edited by you · original: “Built the billing API”/)).toBeVisible();
  const versions = page.getByRole("list", { name: "Versions" });
  await expect(versions.getByRole("listitem")).toHaveCount(2);
  await expect(page.getByRole("link", { name: "Download PDF" })).toHaveAttribute(
    "href",
    /\/export\?format=pdf$/,
  );

  // Hide a section, then reorder.
  await page.getByRole("checkbox", { name: "Include Experience", exact: true }).uncheck();
  await expect(preview).not.toContainText("Ran the weekly release");
  await page.getByRole("button", { name: "Move Experience up" }).click();
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByRole("list", { name: "Changes from your profile" })).toContainText(
    "Hidden sections: Experience",
  );

  // The download is served as a file.
  const pdf = await page.request.get(
    (await page.getByRole("link", { name: "Download PDF" }).getAttribute("href")) as string,
  );
  expect(pdf.headers()["content-type"]).toBe("application/pdf");
  expect(pdf.headers()["content-disposition"]).toContain("attachment");

  // Compare with the job.
  await page.getByRole("button", { name: "Compare this version with the job" }).click();
  await expect(page.getByText(/missing information, not a judgement/)).toBeVisible();

  // Earlier versions are read-only.
  await versions.getByRole("link", { name: "Version 1" }).click();
  await expect(page.getByText("This is an earlier version and cannot be changed.")).toBeVisible();
  await unfold(page, "Resume content");
  await expect(
    page.getByRole("textbox", { name: /Software Engineer — Example Ltd, line 1/ }),
  ).toHaveValue("Built the billing API");

  // Record the submitted version on the application.
  await page.goto(appUrl);
  const submitted = page.getByLabel("Submitted resume");
  const v3 = await submitted.locator("option", { hasText: "version 3" }).getAttribute("value");
  await submitted.selectOption(v3 as string);
  await expect(page.getByRole("status")).toContainText("Recorded the submitted version.");
  await expect(page.getByText(/Recorded:.*version 3/)).toBeVisible();
  await expectAccessible(page);
});

test("cover letter flags its placeholder until it is written", async ({ page }) => {
  await signIn(page, "ada@example.com", "/documents");
  await seedProfile(page);
  await page.getByRole("button", { name: "New general cover letter" }).click();
  await expect(page).toHaveURL(/\/documents\/[0-9a-f-]{36}$/);
  await expect(page.getByText("Placeholder: write this yourself")).toBeVisible();
  await expect(page.getByText("Standard wording").first()).toBeVisible();
  const placeholder = page.getByRole("textbox", { name: /Why I am a fit, line 1/ });
  await placeholder.fill("I enjoy building reliable payment systems.");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByRole("status")).toContainText("Saved");
  await expect(page.getByText("Placeholder: write this yourself")).toHaveCount(0);
});

test("another user's document is not found", async ({ page }) => {
  await signIn(page, "ada@example.com", "/documents");
  const response = await page.goto("/documents/00000000-0000-4000-9b00-000000000999");
  expect(response?.status()).toBe(404);
});

test("an application gets a resume and cover letter in one step, to review first @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await seedProfile(page);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await page.getByRole("button", { name: "Create resume and cover letter" }).click();
  await expect(page.getByRole("status")).toContainText("Ready to review");
  await expect(page.getByRole("button", { name: "Create resume and cover letter" })).toHaveCount(0);
  await expect(page.getByText("to review", { exact: true })).toHaveCount(2);
  await expectAccessible(page);

  await page.getByRole("link", { name: /^Cover letter · / }).click();
  await expect(page).toHaveURL(/\/documents\/[0-9a-f-]{36}$/);
  await expect(page.getByText("Placeholder: write this yourself")).toBeVisible();
  await expect(page.getByText(/Cover letter, version 1, 1 page/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Download PDF" })).toBeVisible();
  // Outside Telegram there is no chat to send it to.
  await expect(page.getByRole("button", { name: "Send PDF to my chat" })).toHaveCount(0);
});

test("a resume over two pages cannot be used until it is fitted @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/documents");
  expect(
    await proxy(page, "me/profile/experience", {
      title: "Software Engineer",
      achievements: Array.from({ length: 20 }, (_, i) => `First role, point ${i + 1}`),
    }),
  ).toBe(201);
  for (const role of ["Second", "Third", "Fourth"])
    expect(
      await proxy(page, "me/profile/experience", {
        title: `${role} role`,
        achievements: Array.from({ length: 20 }, (_, i) => `${role} role, point ${i + 1}`),
      }),
    ).toBe(201);
  await page.getByRole("button", { name: "New general resume" }).click();
  await expect(page).toHaveURL(/\/documents\/[0-9a-f-]{36}$/);
  await expect(page.getByText(/pages long\. Keep it to 2/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Download PDF" })).toHaveCount(0);
  await expectAccessible(page);
  await page.getByRole("button", { name: "Fit to two pages" }).click();
  await expect(page.getByRole("status")).toContainText("Fitted to two pages");
  await expect(page.getByRole("link", { name: "Download PDF" })).toBeVisible();
  await expect(page.getByText(/version 2, 2 pages/)).toBeVisible();
});
