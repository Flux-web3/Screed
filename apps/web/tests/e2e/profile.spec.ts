import { expect, test } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn } from "./helpers";

test.beforeEach(() => mock("reset"));

const PDF = Buffer.from("%PDF-1.4\n% synthetic resume for tests\n");

test("profile overview explains completeness @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/profile");
  await expect(page.getByRole("heading", { name: "Profile completeness" })).toBeVisible();
  await expect(page.getByText("not your suitability for any job")).toBeVisible();
  await expect(page.getByText("no public profiles and no recruiter access")).toBeVisible();
  await expect(page.getByRole("link", { name: "Profile" }).first()).toHaveAttribute(
    "aria-current",
    "page",
  );
  await page.getByLabel("Headline", { exact: true }).fill("Backend engineer");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("status")).toContainText("Saved.");
  await expectAccessible(page);
});

test("import a resume, correct and review items, then finish @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/profile/resume");
  await page.getByLabel(/Resume file/).setInputFiles({
    name: "cv.pdf",
    mimeType: "application/pdf",
    buffer: PDF,
  });
  await page.getByRole("button", { name: "Import resume" }).click();
  await expect(page).toHaveURL(/\/profile\/resume\/[0-9a-f-]{36}$/);
  await expect(page.getByText("were not kept")).toBeVisible();
  await expectAccessible(page);

  const role = page.getByRole("listitem", { name: /Experience: Senior Backend Engineer/ });
  await expect(role).toContainText("From the document");
  await role.getByRole("button", { name: "Accept" }).click();
  await expect(role).toContainText("Added to your profile");

  // The education item has no institution: accepting asks for a correction.
  const education = page.getByRole("listitem", { name: /Education:/ });
  await education.getByRole("button", { name: "Accept" }).click();
  await expect(education.getByRole("alert")).toContainText("institution");
  await education.getByLabel("Institution").fill("Open University");
  await education.getByRole("button", { name: "Save and accept" }).click();
  await expect(education).toContainText("Added to your profile");

  const k8s = page.getByRole("listitem", { name: /Skill: kubernetes/ });
  await k8s.getByRole("button", { name: "Keep unconfirmed" }).click();
  await expect(k8s).toContainText("Added to your profile");
  await page
    .getByRole("listitem", { name: /Language: Spanish/ })
    .getByRole("button", { name: "Reject" })
    .click();

  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Finish review" }).click();
  await expect(page.getByText("Review finished")).toBeVisible();

  // Duplicate upload is detected.
  await page.goto("/profile/resume");
  await page
    .getByLabel(/Resume file/)
    .setInputFiles({ name: "cv.pdf", mimeType: "application/pdf", buffer: PDF });
  await page.getByRole("button", { name: "Import resume" }).click();
  await expect(page.locator(".notice--error")).toContainText("already imported");
  await expect(page.getByRole("link", { name: "Open the earlier import" })).toBeVisible();

  await page.goto("/profile/experience");
  await expect(page.getByRole("region", { name: "Work experience" })).toContainText(
    "Northwind Labs",
  );
  await expect(page.getByRole("region", { name: "Work experience" })).toContainText("From resume");

  await page.goto("/profile/skills");
  const skills = page.getByRole("list", { name: "Your skills" });
  await expect(skills).toContainText("kubernetes");
  await expect(skills).toContainText("From resume, not confirmed");
});

test("unsupported files are refused before upload", async ({ page }) => {
  await signIn(page, "ada@example.com", "/profile/resume");
  await page.getByLabel(/Resume file/).setInputFiles({
    name: "photo.png",
    mimeType: "image/png",
    buffer: Buffer.from("png"),
  });
  await page.getByRole("button", { name: "Import resume" }).click();
  await expect(page.locator(".notice--error")).toContainText("Only PDF and Word");
});

test("edit experience and manage skills", async ({ page }) => {
  await signIn(page, "ada@example.com", "/profile/experience");
  const experience = page.getByRole("region", { name: "Work experience" });
  await experience.getByRole("button", { name: "Add role" }).click();
  await experience.getByLabel("Job title *").fill("Data Analyst");
  await experience.getByLabel("Company").fill("Fabrikam");
  await experience.getByLabel("Achievements").fill("Built Python dashboards");
  await experience.getByRole("button", { name: "Save" }).click();
  await expect(experience).toContainText("Fabrikam");
  await experience.getByRole("button", { name: "Edit Data Analyst" }).click();
  await experience.getByLabel("Company").fill("Fabrikam Ltd");
  await experience.getByRole("button", { name: "Save" }).click();
  await expect(experience).toContainText("Fabrikam Ltd");

  const languages = page.getByRole("region", { name: "Languages" });
  await languages.getByRole("button", { name: "Add language" }).click();
  await languages.getByLabel("Language *").fill("French");
  await languages.getByLabel("Proficiency").selectOption("professional");
  await languages.getByRole("button", { name: "Save" }).click();
  await expect(languages).toContainText("Professional");
  await expectAccessible(page);

  await page.goto("/profile/skills");
  await page.getByLabel("Skill", { exact: true }).fill("Postgres");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("postgresql");
  await page.getByLabel("Skill", { exact: true }).fill("Data viz");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByLabel("Select Data viz to merge")).toBeVisible();
  await page.getByLabel("Skill", { exact: true }).fill("Data visualisation");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByLabel("Select Data visualisation to merge")).toBeVisible();
  await page.getByLabel("Select Data viz to merge").check();
  await page.getByLabel("Select Data visualisation to merge").check();
  await page.getByRole("button", { name: "Merge selected" }).click();
  await expect(page.getByText("also: Data visualisation")).toBeVisible();
  // Scroll back up: axe counts nav chips that sit under the sticky header as undersized.
  await page.evaluate(() => window.scrollTo(0, 0));
  await expectAccessible(page);
});

test("job page and search results show profile evidence; insights explain gaps", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/profile/skills");
  await page.getByLabel("Skill", { exact: true }).fill("Python");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("python");

  // Before the job is opened: then it moves from the search to "Viewed jobs".
  await page.goto("/jobs");
  await expect(page.getByText("Your profile shows 1 of 2 listed skills").first()).toBeVisible();

  await page.goto(`/jobs/${jobId(1)}`);
  const fit = page.getByRole("region", { name: "Your profile and this job" });
  await expect(fit).toContainText("Your profile shows 1 of the 2 skills");
  await expect(fit).toContainText("Not in your profile");
  await expect(fit).toContainText("not an assessment of whether you are qualified");

  await page.goto("/profile/insights");
  await expect(page.getByText("Add target job titles")).toBeVisible();
  await page.goto("/profile/experience");
  await page.getByRole("button", { name: "Add role" }).click();
  await page.getByLabel("Job title *").fill("Backend Engineer");
  await page.getByRole("button", { name: "Save" }).click();
  await page.goto("/profile/insights");
  await expect(page.getByRole("status")).toContainText("Not enough matching jobs");
  await expect(page.getByRole("table")).toContainText("python");
  await expectAccessible(page);
});

test("career preferences reuse the existing preference profile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/profile/preferences");
  await expect(page.getByText("there is one set of preferences")).toBeVisible();
  await page.getByLabel("When could you start?").selectOption("one_month");
  await page.getByLabel(/Countries where you can work/).fill("gb, ie");
  await page.getByRole("button", { name: "Save availability" }).click();
  await expect(page.getByRole("status")).toContainText("Saved.");
});

test("record the resume used for an application", async ({ page }) => {
  await signIn(page, "ada@example.com", "/profile/resume");
  await page
    .getByLabel(/Resume file/)
    .setInputFiles({ name: "cv.pdf", mimeType: "application/pdf", buffer: PDF });
  await page.getByRole("button", { name: "Import resume" }).click();
  await expect(page).toHaveURL(/\/profile\/resume\/[0-9a-f-]{36}$/);
  await page.goto(`/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await page.getByLabel("Resume used").selectOption({ label: "cv.pdf" });
  const materials = page.getByRole("region", { name: "Resume and profile used" });
  await expect(materials).toContainText("Resume: cv.pdf");
  await expect(materials).toContainText("Profile version");
});
