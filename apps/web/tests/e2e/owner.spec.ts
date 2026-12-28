import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn } from "./helpers";

/** The owner's dashboard, and the presses on application links it counts. */
test.beforeEach(() => mock("reset"));

const OWNER = "owner@example.com";
const figure = (page: Page, name: string) =>
  page.getByRole("region", { name, exact: true }).locator(".figure");
const sideways = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

test("only the owner finds the dashboard @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/account");
  await expect(page.getByRole("link", { name: "Open the owner’s dashboard" })).toHaveCount(0);
  await page.goto("/owner");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
  await expect(page.getByText("Link presses")).toHaveCount(0);
  // The browser cannot ask the API for it either, whoever is signed in.
  expect(await page.evaluate(() => fetch("/api/proxy/owner/dashboard").then((r) => r.status))).toBe(
    404,
  );
});

test("a visitor is asked to sign in", async ({ page }) => {
  await page.goto("/owner");
  await expect(page).toHaveURL(/\/login\?next=%2Fowner/);
});

test("the owner reads the numbers for every period @mobile", async ({ page }) => {
  await signIn(page, OWNER, "/account");
  await page.getByRole("link", { name: "Open the owner’s dashboard" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Owner’s dashboard");
  await expect(page.getByRole("link", { name: "30 days" })).toHaveAttribute("aria-current", "page");
  await expect(figure(page, "Accounts")).toHaveText("400");
  await expect(figure(page, "Link presses")).toHaveText("60");
  await expect(figure(page, "Visitors who pressed")).toHaveText("30");
  await expect(page.getByRole("img", { name: /^New accounts per day/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "By source" }).locator("tbody tr")).toHaveCount(2);
  await expectAccessible(page);

  // The numbers of the picture are also in the table.
  await page.getByText("Every day in numbers").click();
  await expect(
    page
      .getByRole("columnheader", { name: "New accounts" })
      .locator("xpath=ancestor::table//tbody/tr"),
  ).toHaveCount(30);

  for (const width of [320, 360, 412]) {
    await page.setViewportSize({ width, height: 800 });
    expect(await sideways(page), `${width}px`).toBeLessThanOrEqual(0);
    for (const table of await page.locator(".ranking").all())
      expect(await table.evaluate((t) => t.scrollWidth - t.parentElement!.clientWidth)).toBe(0);
  }

  await page.getByRole("link", { name: "90 days" }).click();
  await expect(page.getByRole("img", { name: /^Link presses per week/ })).toBeVisible();
  await page.getByRole("link", { name: "Today" }).click();
  await expect(page.getByRole("link", { name: "Today" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("img", { name: /per day/ })).toHaveCount(0); // one bar says nothing
});

test("the owner chooses the dates, and hears why a period is refused", async ({ page }) => {
  await signIn(page, OWNER, "/owner");
  await page.getByText("Choose dates").click();
  await page.getByLabel("First day").fill("2026-11-02");
  await page.getByLabel("Last day").fill("2026-11-04");
  await page.getByRole("button", { name: "Show" }).click();
  await expect(page).toHaveURL(/from=2026-11-02&to=2026-11-04/);
  await expect(figure(page, "New accounts")).toHaveText("3");
  await page.getByLabel("First day").fill("2026-11-09");
  await page.getByRole("button", { name: "Show" }).click();
  await expect(page.locator(".notice--error")).toHaveText(
    "The first day must not be after the last day.",
  );
});

test("before the first press the page says so and shows no figures for it", async ({ page }) => {
  await mock("owner-presses", { any: false });
  await signIn(page, OWNER, "/owner");
  await expect(
    page.getByText(/No press on an application link has been counted yet/),
  ).toBeVisible();
  await expect(figure(page, "Link presses")).toHaveText("0");
  await expect(page.getByRole("region", { name: "By job" })).toHaveCount(0);
});

test("opening an advert is counted once, for a visitor and for a user @mobile", async ({
  page,
  context,
}) => {
  await context.route(/example\.(com|test|org)/, (route) => route.fulfill({ body: "advert" }));
  await page.goto(`/jobs/${jobId(1)}`);
  expect(await mock("clicks")).toEqual([]); // reading the page counts nothing
  const link = page.locator("#job-apply");
  const source = await link.getAttribute("data-advert-source");
  expect(source).toBeTruthy();
  const press = async () => {
    const opened = context.waitForEvent("page");
    await link.click();
    await (await opened).close();
  };
  await press();
  await expect.poll(() => mock("clicks")).toEqual([{ job: jobId(1), source, email: null }]);
  await mock("finish-profile", { email: "ada@example.com" });
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await press();
  await expect.poll(async () => (await mock("clicks")).length).toBe(2);
  expect((await mock("clicks"))[1].email).toBe("ada@example.com");
});

test("the advert opens when counting fails", async ({ page, context }) => {
  await mock("fail-clicks", { fail: true });
  await context.route(/example\.(com|test|org)/, (route) => route.fulfill({ body: "advert" }));
  await page.goto(`/jobs/${jobId(1)}`);
  const opened = context.waitForEvent("page");
  await page.locator("#job-apply").click();
  await expect((await opened).getByText("advert")).toBeVisible();
  await expect(page.locator(".notice--error")).toHaveCount(0);
});
