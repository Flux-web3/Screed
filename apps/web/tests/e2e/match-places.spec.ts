import { expect, test, type Page } from "@playwright/test";

import { cutOff, expectAccessible, mock, signIn } from "./helpers";

const EMAIL = "ada@example.com";

test.beforeEach(() => mock("reset"));

const titles = (page: Page) => page.locator(".job-card__title").allInnerTexts();
const box = (page: Page, name: RegExp) => page.getByRole("checkbox", { name });
const search = (page: Page) => page.getByRole("searchbox", { name: "Find a country or region" });
const chosen = (page: Page) => page.getByRole("list", { name: "Chosen locations" });

async function open(page: Page) {
  await page.locator("summary", { hasText: /^Locations/ }).click();
}

async function matches(page: Page, criteria: object = {}) {
  await signIn(page, EMAIL);
  await page.evaluate(
    (criteria) =>
      fetch("/api/proxy/me/preferences", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
        body: JSON.stringify({ name: "Backend", criteria }),
      }).then((r) => {
        if (!r.ok) throw new Error(String(r.status));
      }),
    criteria,
  );
  await page.goto("/matches");
}

test("ticking places narrows the matches, and each can be taken away again @mobile", async ({
  page,
}) => {
  await matches(page);
  expect(await titles(page)).toHaveLength(3);
  await open(page);
  // Places without a match are not in the way, but can be found.
  await expect(box(page, /^Nigeria 2 matches/)).toBeVisible();
  await expect(box(page, /^Ghana/)).toHaveCount(0);
  await expectAccessible(page);
  expect(await cutOff(page)).toEqual([]);
  await box(page, /^Nigeria/).check();
  await box(page, /^Worldwide/).check();
  await page.getByRole("button", { name: "Show jobs" }).click();
  await expect(page).toHaveURL(/place=worldwide&place=NG/);
  await expect.poll(() => titles(page)).toEqual(["Senior Backend Engineer", "Frontend Engineer"]);
  await expect(chosen(page).getByRole("link")).toHaveCount(2);
  await expectAccessible(page);
  await page.getByRole("link", { name: "Clear all" }).click();
  await expect.poll(async () => (await titles(page)).length).toBe(3);
});

test("the search finds a country by any of its names and keeps what is ticked", async ({
  page,
}) => {
  await matches(page);
  await open(page);
  await box(page, /^Nigeria/).check();
  for (const [text, name] of [
    ["united st", /^USA/],
    ["cote", /^Côte d'Ivoire/],
    ["gh", /^Ghana/],
    ["emea", /^EMEA/],
  ] as const) {
    await search(page).fill(text);
    await expect(box(page, name)).toBeVisible();
    await expect(box(page, /^Nigeria/)).toBeHidden();
  }
  await search(page).fill("atlantis");
  await expect(page.getByText("No country or region by that name.")).toBeVisible();
  // Enter searches with everything ticked, also what the search does not show.
  await search(page).press("Enter");
  await expect(page).toHaveURL(/place=NG/);
});

test("ticked places can be added to the profile, which then shows them @mobile", async ({
  page,
}) => {
  await matches(page, { titles: ["Backend Engineer"], countries: ["NG"] });
  await open(page);
  const add = page.getByRole("button", { name: "Add to my profile" });
  await box(page, /^Nigeria/).check();
  await expect(add).toHaveCount(0); // it is there already
  await box(page, /^Location not stated/).check();
  await expect(add).toHaveCount(0);
  await box(page, /^APAC/).check();
  await add.click();
  await expect(page.getByText("Added to your profile. Your matches are up to date.")).toBeVisible();
  await expect(add).toHaveCount(0);

  await page.goto("/preferences");
  await expect(page.getByText("APAC", { exact: true })).toBeVisible();
  await expect(page.getByText("Nigeria", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Edit Backend" }).click();
  const areas = page.getByRole("group", { name: "Remote jobs open to" });
  await expect(areas.getByRole("checkbox", { name: "APAC" })).toBeChecked();
  await areas.getByRole("checkbox", { name: "EMEA" }).check();
  await page.getByRole("textbox", { name: "Countries" }).fill("Nigeria, ghana, uk");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("APAC, EMEA")).toBeVisible();
  await expect(page.getByText("Nigeria, Ghana, United Kingdom")).toBeVisible();
});

test("no match in a place says why, and what to do", async ({ page }) => {
  await matches(page);
  await page.goto("/matches?place=apac");
  await expect(page.getByText(/outside your profile is never matched/)).toBeVisible();
  await expect(chosen(page).getByRole("link")).toHaveText(/APAC/);
});

test("the matches stay when the locations cannot be loaded or the address is wrong", async ({
  page,
}) => {
  await matches(page);
  await page.goto("/matches?place=ZZ&place=%27+OR+1");
  expect(await titles(page)).toHaveLength(3);
  await expect(chosen(page)).toHaveCount(0);
  await mock("fail-places", { fail: true });
  await page.goto("/matches");
  expect(await titles(page)).toHaveLength(3);
  await expect(page.locator("summary", { hasText: /^Locations/ })).toHaveCount(0);
});

test("the filter works without JavaScript", async ({ page, browser }) => {
  await matches(page);
  const context = await browser.newContext({
    javaScriptEnabled: false,
    storageState: await page.context().storageState(),
    baseURL: new URL(page.url()).origin,
  });
  const plain = await context.newPage();
  await plain.goto("/matches");
  // Keys, not clicks: a click waits for page scripts that never run here.
  await plain.locator("summary", { hasText: /^Locations/ }).press("Enter");
  await box(plain, /^Nigeria/).press("Space");
  await plain.getByRole("button", { name: "Show jobs" }).press("Enter");
  await expect(plain).toHaveURL(/place=NG/);
  expect(await titles(plain)).toHaveLength(2);
  await context.close();
});
