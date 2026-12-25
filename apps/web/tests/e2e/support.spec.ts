import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, mock, signIn } from "./helpers";

/** Support contacts: the owner edits them, everyone reads the active ones. */
test.beforeEach(() => mock("reset"));

const OWNER = "owner@example.com";
const sideways = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

async function add(page: Page, kind: string, label: string, field: string, value: string) {
  await page.getByRole("button", { name: "Add a contact" }).click();
  await page.getByLabel("Type").selectOption({ label: kind });
  await page.getByLabel("Name on the Support page").fill(label);
  await page.getByLabel(field).fill(value);
  await page.getByRole("button", { name: "Add contact" }).click();
  await expect(page.getByRole("status")).toHaveText(`“${label}” is added.`);
}

test("the owner adds, orders, switches, edits and deletes; everyone sees the result @mobile", async ({
  page,
  browser,
}) => {
  const visitor = await (await browser.newContext()).newPage();
  const shown = async () => {
    await visitor.goto("/support");
    const titles = await visitor.locator("main .item__title").allInnerTexts();
    return titles.map((title) => title.replace(/\s*\(opens.*/, ""));
  };
  await visitor.goto("/support");
  await expect(visitor.getByText("There is no support contact at the moment.")).toBeVisible();

  await signIn(page, OWNER, "/owner");
  await page.getByRole("link", { name: "Support contacts" }).click();
  await add(page, "E-mail", "Help desk", "E-mail address", "help@example.com");
  await add(page, "WhatsApp", "Chat with us", "Number with country code", "+234 801 234 5678");
  await expectAccessible(page);
  await page.setViewportSize({ width: 320, height: 740 });
  expect(await sideways(page)).toBeLessThanOrEqual(0);
  expect(await shown()).toEqual(["Help desk", "Chat with us"]);
  await expect(visitor.getByRole("link", { name: "Help desk" })).toHaveAttribute(
    "href",
    "mailto:help@example.com",
  );
  await expect(visitor.getByRole("link", { name: "Chat with us" })).toHaveAttribute(
    "href",
    "https://wa.me/2348012345678",
  );
  await expectAccessible(visitor);

  await page.getByRole("button", { name: "Move up Chat with us" }).click();
  await expect(page.getByRole("status")).toHaveText("“Chat with us” moved up.");
  expect((await shown())[0]).toContain("Chat with us");

  await page.getByRole("switch", { name: "Shown Chat with us" }).click();
  await expect(page.getByRole("status")).toHaveText("“Chat with us” is off.");
  expect(await shown()).toEqual(["Help desk"]);

  await page.getByRole("button", { name: "Edit Help desk" }).click();
  await page.getByLabel("Note (optional)").fill("Answers on weekdays");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("status")).toBeFocused();
  await shown();
  await expect(visitor.getByText("Answers on weekdays")).toBeVisible();

  page.on("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete Help desk" }).click();
  await expect(page.getByRole("status")).toHaveText("“Help desk” is deleted.");
  expect(await shown()).toEqual([]);
  await visitor.context().close();
});

test("a refused contact keeps what was typed and says why", async ({ page }) => {
  await signIn(page, OWNER, "/owner/contacts");
  await page.getByRole("button", { name: "Add a contact" }).click();
  await page.getByLabel("Name on the Support page").fill("Help");
  await page.getByLabel("E-mail address").fill("refuse me");
  await page.getByRole("button", { name: "Add contact" }).click();
  await expect(page.locator("main").getByRole("alert")).toHaveText("Enter an e-mail address");
  await expect(page.getByLabel("E-mail address")).toHaveValue("refuse me");
});

test("only the owner can open the editor; Support is linked from every page", async ({ page }) => {
  await signIn(page, "ada@example.com", "/account");
  await page.goto("/owner/contacts");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
  await page.goto("/account");
  await page
    .getByRole("navigation", { name: "Footer" })
    .getByRole("link", { name: "Support" })
    .click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Support");
});
