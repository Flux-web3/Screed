import { expect, test, type Page } from "@playwright/test";

import { JOBS, detail } from "../mock-api/fixtures.mjs";
import { alert, cutOff, expectAccessible, jobId, mock, signIn } from "./helpers";

test.beforeEach(() => mock("reset"));

const VACANCY = `Job title: Data Engineer
Company: Acme Ltd
Location: Lagos
Deadline: 2030-01-20
Pay: around 5 000
Requirements: SQL; Python`;
const APPLICATION = /\/applications\/[0-9a-f-]{36}$/;

async function read(page: Page, { url, text }: { url?: string; text?: string }) {
  if (url) await page.getByLabel("Link to the vacancy").fill(url);
  if (text) await page.getByLabel("Text of the vacancy").fill(text);
  await page.getByRole("button", { name: "Read the vacancy" }).click();
  await expect(page).toHaveURL(/\/applications\/capture\/[0-9a-f-]{36}$/);
}

test("text and a link become a reviewed application with its own record @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/applications/new");
  await expectAccessible(page);
  await read(page, { url: "https://boards.example.com/jobs/7", text: VACANCY });

  // Nothing is an application yet, and every value says how sure it is.
  const form = page.getByRole("form", { name: "Check the vacancy" });
  await expect(form.getByLabel("Job title *")).toHaveValue("Data Engineer");
  await expect(form.getByLabel("Job title *")).toHaveAccessibleDescription(
    /Read from the text: “Job title: Data Engineer”/,
  );
  await expect(form.getByLabel("Location")).toHaveAccessibleDescription(/please check/);
  await expect(form.getByLabel("Pay, as written")).toHaveAccessibleDescription(/A guess/);
  await expect(form.getByLabel("Employment")).toHaveValue(""); // not found, so not invented
  await expect(form.getByLabel("What they ask for")).toHaveValue("SQL\nPython");
  await expectAccessible(page);
  expect(await cutOff(page)).toEqual([]);
  await page.goto("/applications");
  await expect(page.getByRole("heading", { name: "Track your first application" })).toBeVisible();

  // The draft waits; the user corrects one value and saves.
  await page.goto("/applications/new");
  await page.getByRole("link", { name: "Data Engineer, Acme Ltd" }).click();
  await form.getByLabel("Pay, as written").fill("6 000 a month");
  await form.getByLabel("Location").fill("");
  await form.getByRole("button", { name: "Save to my applications" }).click();
  await expect(page).toHaveURL(APPLICATION);
  await expect(page.locator(".job-hero")).toContainText("Not sent");
  await expect(page.locator(".job-hero")).not.toContainText("Lagos");
  const vacancy = page.getByRole("region", { name: "The vacancy" });
  await expect(vacancy).toContainText("6 000 a month (changed by you)");
  await expect(vacancy).toContainText("What they ask for (read from the text, confirmed by you)");
  await expect(page.getByText("Last day to apply: 20 Jan 2030")).toBeVisible();
  await expectAccessible(page);

  // The same vacancy again is recognised, before and after the review.
  await page.goto("/applications/new");
  await expect(page.getByText("Waiting for your review")).toHaveCount(0);
  await read(page, { text: VACANCY });
  await expect(page.getByText("You already track what looks like the same vacancy")).toBeVisible();
  await form.getByRole("button", { name: "Save to my applications" }).click();
  await expect(alert(page)).toContainText("already track");
  await expect(page.getByRole("link", { name: "Open the existing one" })).toBeVisible();
  await form.getByRole("button", { name: "Discard" }).click();
  await expect(page).toHaveURL(/\/applications\/new$/);
});

test("a link alone is kept, matched to a listed job, and never opened", async ({ page }) => {
  const visited: string[] = [];
  page.on("request", (r) => visited.push(new URL(r.url()).hostname));
  const link = detail(JOBS[0]!).apply_url!;
  await signIn(page, "ada@example.com", "/applications/new");
  await page.getByRole("button", { name: "Read the vacancy" }).click();
  await expect(alert(page)).toContainText("Give the link, the text or a file");
  await page.getByLabel("Link to the vacancy").fill("not a link");
  await page.getByRole("button", { name: "Read the vacancy" }).click();
  await expect(alert(page)).toContainText("not a link to a web page");
  await read(page, { url: link });
  await expect(page.getByText("did not open the page")).toBeVisible();
  await expect(page.getByText("SCREED lists a job under this link")).toBeVisible();
  await expect(page.getByLabel("Company *")).toHaveValue("");
  await page.getByLabel(/It is this job/).check();
  await expect(page.getByLabel("Company *")).not.toHaveAttribute("required");
  expect(visited).not.toContain(new URL(link).hostname);
});

test("a file is read by SCREED; a screenshot is read on the device @mobile", async ({ page }) => {
  test.slow(); // The recogniser is several megabytes of WebAssembly.
  await signIn(page, "ada@example.com", "/applications/new");
  const file = page.getByLabel("Or a file or screenshot");
  const submit = page.getByRole("button", { name: "Read the vacancy" });
  await file.setInputFiles({ name: "x.exe", mimeType: "application/x", buffer: Buffer.from("x") });
  await submit.click();
  await expect(alert(page)).toContainText("Use a PDF, a Word (.docx) file");
  await file.setInputFiles({
    name: "vacancy.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from(VACANCY),
  });
  await submit.click();
  await expect(page.getByText("Read from your file. The file itself was not kept.")).toBeVisible();
  await expect(page.getByLabel("Company *")).toHaveValue("Acme Ltd");

  // Draw a vacancy, take its picture, and give SCREED only the picture.
  const drawing = await page.context().newPage();
  await drawing.setViewportSize({ width: 900, height: 320 });
  await drawing.setContent(
    `<pre style="font:32px/1.6 sans-serif;color:#000;background:#fff;margin:20px">${VACANCY}</pre>`,
  );
  const buffer = await drawing.screenshot();
  await drawing.close();
  await page.goto("/applications/new");
  const requests: { host: string; path: string; type: string }[] = [];
  page.context().on("request", (r) => {
    const { host, pathname } = new URL(r.url());
    requests.push({ host, path: pathname, type: r.headers()["content-type"] ?? "" });
  });
  await file.setInputFiles({ name: "shot.png", mimeType: "image/png", buffer });
  await submit.click();
  await expect(page.getByText("Read from your picture on this device")).toBeVisible({
    timeout: 60_000,
  });
  await expect(page.getByLabel("Job title *")).toHaveValue("Data Engineer");
  await expect(page.getByLabel("Company *")).toHaveValue("Acme Ltd");
  // The recogniser came from this site, and the picture went nowhere.
  expect(requests.some((r) => r.path === "/ocr/worker.min.js")).toBe(true);
  expect(new Set(requests.map((r) => r.host))).toEqual(new Set([new URL(page.url()).host]));
  expect(requests.filter((r) => /image|octet|multipart/.test(r.type))).toEqual([]);
});

test("contacts, what happened, corrections and the common timeline @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(APPLICATION);
  await page.getByRole("button", { name: "I applied" }).click();
  const status = page.getByLabel("Current status");
  await expect(status).toHaveValue("applied");

  const contacts = page.getByRole("region", { name: "Contacts" });
  await contacts.getByText("Add a contact").click();
  const add = page.getByRole("form", { name: "Add a contact" });
  await add.getByLabel("Name").fill("Grace Hopper");
  await add.getByLabel("Email").fill("grace@example.com");
  await add.getByRole("button", { name: "Add contact" }).click();
  await expect(contacts.getByRole("link", { name: "grace@example.com" })).toBeVisible();

  const history = page.getByRole("list", { name: "Application history" });
  await page.getByText("Record what happened", { exact: true }).click();
  const log = page.getByRole("form", { name: "Record what happened" });
  await log.getByLabel("With").selectOption({ label: "Grace Hopper" });
  await log.getByLabel("Day it happened").fill("2026-12-02");
  await log.getByLabel("Note").fill("Asked for my notice period");
  await expectAccessible(page);
  await log.getByRole("button", { name: "Add to history" }).click();
  await expect(log).toHaveCount(0);
  await expect(history).toContainText("Email received, Grace Hopper");
  await expect(history).toContainText("Asked for my notice period");

  // An assessment can move the application in the same step.
  await page.getByText("Record what happened", { exact: true }).click();
  await log.getByLabel("What").selectOption("assessment_received");
  await expect(log.getByLabel(/Also move this application to Assessment/)).toBeChecked();
  await log.getByRole("button", { name: "Add to history" }).click();
  await expect(status).toHaveValue("assessment");

  // A correction replaces the text and keeps the first version readable.
  const entry = history.getByRole("listitem").filter({ hasText: "Email received" });
  await entry.getByText("Correct", { exact: false }).last().click();
  const fix = page.getByRole("form", { name: "Correct Email received" });
  await expect(fix.getByLabel("Day it happened")).toHaveValue("2026-12-02");
  await fix.getByLabel("Note").fill("Asked for my start date");
  await expectAccessible(page);
  await fix.getByRole("button", { name: "Save correction" }).click();
  await expect(fix).toHaveCount(0);
  await entry.getByText("Corrected once").click();
  await expect(entry).toContainText("“Asked for my notice period”");
  await entry.getByText("Correct Email received").click();
  await fix.getByRole("button", { name: "It did not happen" }).click();
  await expect(entry).toContainText("taken back");

  await page.goto("/applications?view=timeline");
  const all = page.getByRole("list", { name: "Timeline of all applications" });
  await expect(all).toContainText("Applied → Assessment");
  await expectAccessible(page);
  expect(await cutOff(page)).toEqual([]);
  await page.getByRole("link", { name: "Contact with employers" }).click();
  await expect(all.locator("> li")).toHaveCount(1);
  await expect(all).toContainText("Asked for my start date");

  await page.goBack();
  await page.goBack();
  await contacts.getByText("Edit Grace Hopper").click();
  page.once("dialog", (d) => d.accept());
  await contacts.getByRole("button", { name: "Delete contact" }).click();
  await expect(contacts).toContainText("Nobody yet");
  await expect(history).not.toContainText("Grace");
});

test("the calendar shows a month of dates in the reader's time zone @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(APPLICATION);
  const url = page.url();
  await page.getByText("Schedule an interview").click();
  await page.getByLabel("Date and time *").fill("2030-03-04T10:30");
  await page.getByLabel("Type").selectOption("assessment");
  await page.getByRole("button", { name: "Add interview" }).click();
  await expect(page.getByRole("region", { name: "What is next" })).toContainText("Assessment, ");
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
  expect(await cutOff(page)).toEqual([]);
  await page.getByRole("button", { name: "Next month" }).click();
  await expect(page.getByRole("heading", { name: "April 2030" })).toBeVisible();
  await expect(entries).toContainText("Nothing in April 2030");
  await page.getByRole("button", { name: "Previous month" }).click();
  await entries.getByRole("link", { name: /^Assessment: / }).click();
  await expect(page).toHaveURL(url);
});

test("a post that asks for money is shown with a warning, and is not blocked @mobile", async ({
  page,
}) => {
  await signIn(page, "ada@example.com", "/applications/new");
  await read(page, {
    url: "https://t.me/jobs/7",
    text: `${VACANCY}\nRegistration fee: 5000 before the interview.`,
  });
  const warning = page.getByRole("region", { name: "Before you trust this vacancy" });
  await expect(warning).toContainText("It seems to ask applicants for money.");
  await expect(warning).toContainText("Registration fee: 5000 before the interview.");
  await expect(warning).toContainText("It cannot tell whether a job is real.");
  await expect(page.getByText("not the employer's own page")).toBeVisible();
  await expectAccessible(page);
  expect(await cutOff(page)).toEqual([]);
  await page.getByRole("button", { name: "Save to my applications" }).click();
  await expect(page).toHaveURL(APPLICATION);
});
