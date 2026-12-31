import { expect, test, type Page } from "@playwright/test";

import { buildSearch, expectAccessible, mock, open, signIn } from "./helpers";

test.beforeEach(() => mock("reset"));

const chips = (page: Page) =>
  page.getByRole("list", { name: "Active filters" }).getByRole("listitem");
const search = (page: Page) => page.getByRole("button", { name: "Search", exact: true }).click();
const params = (page: Page, name: string) => new URL(page.url()).searchParams.getAll(name);

test("each search adds to the list, and the list can be shortened or cleared", async ({ page }) => {
  await buildSearch(page);
});

test("any of the roles finds a job, and Back undoes the last step", async ({ page }) => {
  await page.goto("/jobs?q=backend");
  const cards = page.locator(".job-list > li");
  await expect(cards).toHaveCount(1);
  await page.getByLabel("Keywords").fill("frontend");
  await page.getByLabel("Keywords").press("Enter");
  await expect(cards).toHaveCount(2);
  await expect(page).toHaveTitle(/“backend” or “frontend”/);
  await page.goBack();
  await expect(page).toHaveURL(/\/jobs\?q=backend$/);
  await expect(chips(page)).toHaveText([/backend/]);
  await expect(cards).toHaveCount(1);
});

test("nothing new changes nothing", async ({ page }) => {
  await page.goto("/jobs?q=backend&place=Nigeria&cursor=x");
  await page.evaluate(() => Object.assign(window, { samePage: true })); // gone after a load
  await search(page); // both boxes empty
  await page.getByLabel("Keywords").fill(" Backend ");
  await page.getByLabel("Location", { exact: true }).fill("nigeria");
  await search(page);
  await expect(page.getByLabel("Keywords")).toHaveValue("");
  await expect(page).toHaveURL(/cursor=x/);
  expect(await page.evaluate(() => "samePage" in window)).toBe(true);
});

test("lists are split, and a town keeps its country", async ({ page }) => {
  await page.goto("/jobs");
  await page.getByLabel("Keywords").fill("nurse, driver");
  await page.getByLabel("Location", { exact: true }).fill("Nigeria, Ghana, Lagos, Nigeria");
  await search(page);
  await expect(page).toHaveURL(/q=nurse/);
  expect(params(page, "q")).toEqual(["nurse", "driver"]);
  expect(params(page, "place")).toEqual(["Nigeria", "Ghana", "Lagos, Nigeria"]);
});

test("filters keep the entries, and a new entry goes back to the first page", async ({ page }) => {
  await page.goto("/jobs?q=engineer&place=EMEA&sort=recent&cursor=x");
  await open(page, "Arrangement");
  await page.getByRole("checkbox", { name: "Remote" }).check();
  await page.getByRole("button", { name: "Show results" }).first().click();
  await expect(page).toHaveURL(/\/jobs\?q=engineer&place=EMEA&work_mode=remote&sort=recent$/);
  await page.goto("/jobs?q=engineer&place=EMEA&cursor=x");
  await page.getByLabel("Location", { exact: true }).fill("Ghana");
  await search(page);
  await expect(page).toHaveURL(/\/jobs\?q=engineer&place=EMEA&place=Ghana$/);
});

test("the sixth waits in its box until one is removed", async ({ page }) => {
  await page.goto("/jobs?q=a&q=b&q=c&q=d&q=e");
  const words = page.getByLabel("Keywords");
  await words.fill("nurse");
  await search(page);
  const message = page.getByText("You can search for up to 5 roles at once.");
  await expect(message).toBeVisible();
  await expect(words).toHaveValue("nurse");
  await expect(chips(page)).toHaveCount(5);
  await expectAccessible(page);
  await search(page); // still too many
  await expect(words).toHaveValue("nurse");
  await page.getByRole("link", { name: "Remove filter: “c”" }).click();
  await expect(chips(page)).toHaveText([/a/, /b/, /d/, /e/, /nurse/]);
  await expect(message).toHaveCount(0);
  await expect(words).toHaveValue("");
});

test("an address from before keeps what it means; a search elsewhere starts anew", async ({
  page,
}) => {
  await page.goto("/jobs?q=nurse,+driver&location=Lagos");
  await expect(chips(page)).toHaveText([/nurse, driver/, /Lagos/]);
  await page.getByLabel("Location", { exact: true }).fill("Ghana");
  await search(page);
  await expect(page).toHaveURL(/place=Ghana/);
  expect(params(page, "location")).toEqual(["Lagos"]);
  expect(params(page, "q")).toEqual(["nurse, driver"]);
  await page.goto("/");
  const box = page.locator(".search-bar input[name=q]").first();
  await box.fill("backend");
  await box.press("Enter");
  await expect(page).toHaveURL(/\/jobs\?q=backend$/);
});

test("a saved search opens with every value", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs?q=backend&q=frontend&place=Nigeria&place=EMEA");
  await page.getByLabel("Name for this search").fill("Two roles");
  await page.getByRole("button", { name: "Save search" }).click();
  await expect(page.getByText(/Search saved/)).toBeVisible();
  await page.goto("/searches");
  await expect(page.getByText("“backend”, “frontend”, Nigeria, EMEA")).toBeVisible();
  await page.getByRole("link", { name: "Two roles" }).click();
  await expect(chips(page)).toHaveText([/backend/, /frontend/, /Nigeria/, /EMEA/]);
});

test.describe("on a phone", () => {
  test.use({ hasTouch: true, isMobile: true });
  for (const width of [320, 390]) {
    test(`ten entries fit a ${width} px screen`, async ({ page }) => {
      await page.setViewportSize({ width, height: 720 });
      const long = "Senior infrastructure and platform reliability engineering manager";
      const query = new URLSearchParams([
        ...["product manager", "x".repeat(120), "nurse", "designer", long].map((q) => ["q", q]),
        ...["Nigeria", "EMEA", "Lagos, Nigeria", "Berlin", "Middle East"].map((p) => ["place", p]),
      ]);
      await page.goto(`/jobs?${query}`);
      await expect(chips(page)).toHaveCount(10);
      for (const link of await chips(page).getByRole("link").all()) {
        const box = (await link.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(width);
        expect(Math.round(box.height)).toBeGreaterThanOrEqual(44);
      }
      await expectAccessible(page);
    });
  }
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });
  test("each search adds, and each chip removes", async ({ page }) => {
    await page.goto("/jobs?q=backend&place=EMEA");
    await page.getByLabel("Keywords").fill("frontend");
    await page.getByLabel("Location", { exact: true }).fill("Nigeria, Ghana");
    // Keys, not clicks: a click waits for page scripts that never run here.
    await page.getByRole("button", { name: "Search", exact: true }).press("Enter");
    await expect(page).toHaveURL(/q=frontend/);
    await expect(chips(page)).toHaveText([/backend/, /frontend/, /EMEA/, /Nigeria/, /Ghana/]);
    await expect(page.getByLabel("Keywords")).toHaveValue("");
    await page.getByRole("link", { name: "Remove filter: “backend”" }).press("Enter");
    await expect(page).not.toHaveURL(/q=backend/);
    await expect(chips(page)).toHaveText([/frontend/, /EMEA/, /Nigeria/, /Ghana/]);
  });
});

test("a search finds the role; the whole adverts are searched only when asked", async ({
  page,
}) => {
  await page.goto("/jobs?q=services");
  await expect(page.getByRole("heading", { name: "No jobs match these filters" })).toBeVisible();
  await expect(page.getByText("that are this role or close to it")).toBeVisible();
  await page.getByRole("link", { name: "Also show jobs that only mention these words" }).click();
  await expect(page).toHaveURL(/search_in=advert/);
  await expect(page.locator(".job-list > li")).toHaveCount(20);
  await expect(chips(page)).toHaveText([/services/, /Anywhere in the advert/]);
  // Another role keeps the choice, and one tap takes it back.
  await page.getByLabel("Keywords").fill("designer");
  await search(page);
  await expect(page).toHaveURL(/q=designer.*search_in=advert/);
  await page.getByRole("link", { name: "Remove filter: Anywhere in the advert" }).click();
  await expect(page).not.toHaveURL(/search_in/);
});

test("jobs whose employer sponsors a visa can be found, with the advert's words @mobile", async ({
  page,
}) => {
  await page.goto("/jobs?support=visa_sponsorship&support=car");
  const cards = page.locator(".job-list > li");
  await expect(cards).toHaveCount(1);
  await expect(cards).toContainText("Visa sponsorship");
  await expect(chips(page)).toHaveText([/Visa sponsorship/]);
  await expectAccessible(page);
  await cards.getByRole("link", { name: "Senior Backend Engineer" }).click();
  const facts = page.getByRole("complementary", { name: "Job summary" });
  await expect(facts).toContainText("The advert says: “Visa sponsorship is available”");
});
