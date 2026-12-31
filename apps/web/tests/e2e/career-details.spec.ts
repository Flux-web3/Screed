import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, mock, signIn, unfold } from "./helpers";

test.beforeEach(() => mock("reset"));

/** An application made elsewhere, opened. */
async function add(page: Page, company: string, title: string) {
  await page.goto("/applications/new");
  await page.getByLabel("Company *").fill(company);
  await page.getByLabel("Job title *").fill(title);
  await page.getByRole("button", { name: "Add application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
}

const fits = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

test("screening is a stage of its own @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications");
  await add(page, "Globex", "Designer");
  await page.getByLabel("Current status").selectOption("screening");
  await expect(page.locator('.stage-track [data-stage="screening"]')).toHaveAttribute(
    "aria-current",
    "step",
  );
  await expectAccessible(page);
  await page.goto("/applications");
  await expect(page.getByRole("heading", { name: /Screening \(1\)/ })).toBeVisible();
  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    expect(await fits(page), `${width}`).toBe(true);
  }
});

test("archive an application and take it back out @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications");
  await add(page, "Globex", "Designer");
  await unfold(page, "Archive or delete");
  await page.getByRole("button", { name: "Archive application" }).click();
  await expect(page.getByText("It is off your board")).toBeVisible();
  await expectAccessible(page);

  await page.goto("/applications");
  await expect(page.getByText("Everything you track is archived.")).toBeVisible();
  await page.getByRole("link", { name: "1 more in the archive" }).click();
  await expect(page.getByRole("heading", { name: "Archived applications" })).toBeVisible();
  await page.getByRole("link", { name: "Designer", exact: true }).click();
  await page.getByRole("button", { name: "Take out of the archive" }).click();
  await expect(page.getByText("It is off your board")).toHaveCount(0);
  await expect(page.getByLabel("Current status")).toHaveValue("applied");
  await page.goto("/applications");
  await expect(page.getByRole("link", { name: "Designer", exact: true })).toBeVisible();
  await expect(page.getByText("in the archive")).toHaveCount(0);
});

test("contacts: add, correct and remove @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications");
  await add(page, "Globex", "Designer");
  await unfold(page, "Contacts");
  const contacts = page.getByRole("region", { name: "Contacts" });
  await contacts.getByText("Add a contact").click();
  await contacts.getByLabel("Name *").fill("Ngozi Example");
  await contacts.getByLabel("Email").fill("ngozi@example.com");
  await contacts.getByRole("button", { name: "Add contact" }).click();
  await expect(contacts.getByRole("link", { name: "ngozi@example.com" })).toHaveAttribute(
    "href",
    "mailto:ngozi@example.com",
  );
  await contacts.getByText("Change Ngozi Example").click();
  const row = contacts.getByRole("listitem");
  await row.getByLabel("Role").fill("Recruiter");
  await row.getByRole("button", { name: "Save contact" }).click();
  await expect(row).toContainText("Ngozi Example, Recruiter");
  await expectAccessible(page);
  await row.getByRole("button", { name: "Remove contact" }).click();
  await expect(contacts.getByRole("listitem")).toHaveCount(0);
});

test("offers: write down, compare without conversion, decide @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/applications/offers");
  await expect(page.getByRole("heading", { name: "No offers yet" })).toBeVisible();
  for (const [company, title, amount, currency, day] of [
    ["Globex", "Designer", "450000", "ngn", "2030-02-10"],
    ["Initech", "Design Lead", "2500", "USD", "2030-02-01"],
  ] as const) {
    await add(page, company, title);
    await unfold(page, "Offer");
    const offer = page.getByRole("region", { name: "Offer" });
    await offer.getByText("Write down an offer").click();
    await offer.getByLabel("Pay offered").fill(amount);
    await offer.getByLabel("Currency").fill(currency);
    await offer.getByLabel("Answer by").fill(day);
    await offer.getByRole("button", { name: "Save offer" }).click();
    await expect(offer).toContainText(
      `${currency.toUpperCase()} ${Number(amount).toLocaleString("en")} a month`,
    );
    await expect(offer).toContainText("answer by");
  }
  await expectAccessible(page);

  await page.goto("/applications/offers");
  const offers = page.getByRole("list", { name: "Offers" }).locator("> li");
  await expect(offers).toHaveCount(2);
  await expect(offers.first()).toContainText("Initech"); // the first to answer
  await expect(offers.first()).toContainText("USD 30,000");
  await expect(page.getByText("SCREED does not convert them")).toBeVisible();
  await expectAccessible(page);
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    expect(await fits(page), `${width}`).toBe(true);
  }

  await offers.first().getByRole("link").click();
  const offer = page.getByRole("region", { name: "Offer" });
  await offer.getByText("Change the offer or your decision").click();
  await offer.getByLabel("Your decision").selectOption("accepted");
  await offer.getByRole("button", { name: "Save offer" }).click();
  await expect(offer).toContainText("accepted, on");
  await page.goto("/applications/offers");
  await expect(offers.first()).toContainText("Globex");
});
