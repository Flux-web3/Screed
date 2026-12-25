import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn } from "./helpers";

test.beforeEach(() => mock("reset"));

/** An application that was sent, open in the browser. */
async function applied(page: Page, on = "2026-11-02") {
  await signIn(page, "ada@example.com", `/jobs/${jobId(1)}`);
  await page.getByRole("button", { name: "Track application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await page.getByLabel("Date you applied").fill(on);
  await page.getByRole("button", { name: "I applied" }).click();
  await expect(page.getByLabel("Current status")).toHaveValue("applied");
}

test("a follow-up is suggested with its reason, planned, snoozed and dropped @mobile", async ({
  page,
}) => {
  await applied(page);
  const section = page.getByRole("region", { name: "Follow-up", exact: true });
  const next = page.getByRole("region", { name: "What is next" });
  const history = page.getByRole("list", { name: "Application history" });
  const suggested = section.getByRole("group", { name: "Suggested follow-up" });
  await expect(next).toContainText("SCREED suggests following up now");
  await expect(suggested).toContainText("they gave no answer time");
  await expect(suggested).toContainText("general guidance");
  await expect(suggested).toContainText("this is a recommendation");
  await expectAccessible(page);

  // Reminders are off for this user, so the button promises a date and no message.
  await expect(suggested.getByRole("button", { name: /^Remind me/ })).toHaveCount(0);
  await suggested.getByRole("button", { name: /^Plan for/ }).click();
  await expect(suggested).toHaveCount(0);
  await expect(history).toContainText("Follow-up scheduled");
  const planned = await section.getByLabel("Next follow-up").inputValue();
  expect(planned).not.toBe("");
  await next.getByRole("button", { name: "In a week" }).click();
  await expect(section.getByLabel("Next follow-up")).not.toHaveValue(planned);

  await next.getByText("Not needed").click();
  const drop = next.getByRole("form", { name: "Drop this follow-up" });
  await drop.getByLabel("Reason").fill("They called me");
  await expectAccessible(page);
  await drop.getByRole("button", { name: "Drop it" }).click();
  await expect(history).toContainText("Follow-up not needed");
  await expect(history).toContainText("They called me");

  // The suggestion is back, since nothing else changed; dismissed, it stays away.
  await section.getByText("Dismiss this suggestion").click();
  await section.getByRole("button", { name: "Dismiss", exact: true }).click();
  await expect(section).toContainText("You dismissed the suggestion");
  await page.reload();
  await expect(suggested).toHaveCount(0);
});

test("what the employer said decides when to follow up", async ({ page }) => {
  await applied(page);
  const section = page.getByRole("region", { name: "Follow-up", exact: true });
  await section.getByText("What the employer said about answering").click();
  const said = section.getByRole("form", { name: "What the employer said about answering" });
  await said.getByLabel("They answer by").fill("2030-02-01");
  await said.getByRole("button", { name: "Save what they said" }).click();
  await expect(section).toContainText("Suggested: follow up on 2 Feb 2030");
  await expect(section).toContainText("you recorded it");
  await expect(section).not.toContainText("this is a recommendation");
  // A date of the user's own is allowed, with a warning that it is early.
  await section.getByLabel("Next follow-up").fill("2030-01-20T09:00");
  await section.getByRole("button", { name: "Save follow-up", exact: true }).click();
  await expect(section).toContainText("before the day they said they would answer by");
  await section.getByRole("button", { name: "Clear" }).click();

  await section.getByText("What the employer said about answering").click();
  await said.getByLabel("They asked not to be contacted").check();
  await said.getByRole("button", { name: "Save what they said" }).click();
  await expect(section).toContainText("they asked not to be contacted");
  await expect(section.getByRole("group", { name: "Suggested follow-up" })).toHaveCount(0);
});

test("write a message, save it, record it as sent, then their answer @mobile", async ({
  page,
  context,
  browserName,
}) => {
  if (browserName === "chromium")
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await applied(page);
  const section = page.getByRole("region", { name: "Follow-up", exact: true });
  await section.getByText("Write the message").click();
  await section.getByRole("button", { name: "Write a message" }).click();
  const message = section.getByRole("form", { name: "Your message" });
  await expect(message).toContainText("SCREED does not send it");
  await expect(message).toContainText("The name of a contact");
  await expect(message.locator('a[href^="mailto:"]')).toHaveCount(0);
  await message.getByLabel("Message").fill("Hello,\n\nMy own words.");
  await message.getByRole("button", { name: "Copy message" }).click();
  await expect(section).toContainText("Message copied.");
  await expectAccessible(page);
  await message.getByRole("button", { name: "Save draft" }).click();
  await expect(section).toContainText("Draft saved.");
  await page.reload();
  await expect(message.getByLabel("Message")).toHaveValue("Hello,\n\nMy own words.");

  await section.getByText("Record a follow-up you sent").click();
  await section.getByRole("button", { name: "Save follow-up you sent" }).click();
  const sent = section.getByRole("list", { name: "Follow-ups you sent" });
  await expect(sent).toContainText("email. No answer recorded");

  await section.getByText("They answered").click();
  const answer = section.getByRole("form", { name: "Record their answer" });
  await answer.getByLabel("They will decide by").fill("2030-02-01");
  await answer.getByLabel("What they said").fill("Still deciding");
  await expectAccessible(page);
  await answer.getByRole("button", { name: "Save their answer" }).click();
  await expect(sent).toContainText("Answered");
  await expect(section).toContainText("Suggested: follow up on 2 Feb 2030");
  await expect(page.getByRole("list", { name: "Application history" })).toContainText(
    "Still deciding",
  );
});

test("when a change fails, it says so and keeps what was typed", async ({ page }) => {
  await applied(page);
  const section = page.getByRole("region", { name: "Follow-up", exact: true });
  await section.getByText("Record a follow-up you sent").click();
  await page.route("**/me/applications/*/follow-up", (route) =>
    route.fulfill({
      status: 409,
      json: { detail: "You have just recorded a follow-up", code: "already_recorded" },
    }),
  );
  const form = section.getByRole("form", { name: "Record a follow-up you sent" });
  await form.getByLabel("How you followed up").selectOption("phone");
  await form.getByRole("button", { name: "Save follow-up you sent" }).click();
  await expect(page.locator(".notice--error")).toContainText("just recorded a follow-up");
  await expect(form.getByLabel("How you followed up")).toHaveValue("phone");

  await section.getByText("Write the message").click();
  await page.route("**/follow-up/message**", (route) => route.abort());
  await section.getByRole("button", { name: "Write a message" }).click();
  await expect(section.locator(".notice--error")).toBeVisible();
  await expect(section.getByRole("button", { name: "Write a message" })).toBeEnabled();
});

test("interview rounds: another time zone, moving, cancelling and a review @mobile", async ({
  page,
}) => {
  await applied(page);
  const interviews = page.getByRole("region", { name: "Interviews and assessments" });
  const history = page.getByRole("list", { name: "Application history" });
  const add = interviews.getByRole("form", { name: "Schedule an interview or assessment" });
  await interviews.getByText("Schedule an interview").click();
  await add.getByLabel("Date and time *").fill("2030-03-04T10:30");
  await add.getByLabel("Time zone in the invitation").fill("Mars/Base");
  await add.getByRole("button", { name: "Add interview" }).click();
  await expect(add.getByRole("alert")).toContainText("not a time zone");
  await add.getByLabel("Time zone in the invitation").fill("Asia/Tokyo");
  await add.getByLabel("Round", { exact: true }).fill("2");
  await add.getByLabel("Name of this step").fill("Panel");
  await add.getByLabel("What they asked you to do or bring").fill("Bring your portfolio");
  await add.getByRole("button", { name: "Add interview" }).click();
  await expect(interviews).toContainText("Round 2: Panel");
  await expect(interviews).toContainText("4 Mar 2030, 10:30 in Asia/Tokyo");
  await expect(interviews).toContainText("They asked: Bring your portfolio");

  await interviews.getByText("Reschedule or edit").click();
  const edit = interviews.getByRole("form", { name: "Edit interview" });
  // The form shows the time as the invitation gave it, not the reader's.
  await expect(edit.getByLabel("Date and time *")).toHaveValue("2030-03-04T10:30");
  await edit.getByLabel("Date and time *").fill("2030-03-06T15:00");
  await edit.getByLabel("Why it moved").fill("A holiday there");
  await expectAccessible(page);
  await edit.getByRole("button", { name: "Save interview" }).click();
  await expect(history).toContainText("Interview moved");
  await expect(history).toContainText("It was planned for");
  await expect(history).toContainText("A holiday there");
  // One that is still to come cannot be reviewed.
  await expect(interviews.getByText("Review how it went")).toHaveCount(0);

  await interviews.locator("summary", { hasText: "Cancel interview" }).click();
  await interviews.getByLabel("Why it was cancelled").fill("Position on hold");
  await interviews.getByRole("button", { name: "Cancel this interview" }).click();
  await expect(interviews).toContainText("Cancelled");
  await expect(history).toContainText("Position on hold");

  await interviews.getByText("Schedule an interview").click();
  await add.getByLabel("Date and time *").fill("2026-11-20T09:00");
  await add.getByRole("button", { name: "Add interview" }).click();
  await interviews.getByText("Review how it went").click();
  const review = interviews.getByRole("form", { name: "Review how it went" });
  await review.getByLabel("How did it go?").selectOption("4");
  await review.getByLabel("What they asked").fill("Why this team?");
  await expectAccessible(page);
  await review.getByRole("button", { name: "Save review" }).click();
  await expect(interviews).toContainText("Well (4 of 5)");
  await expect(interviews).toContainText("Why this team?");
  await expect(history).toContainText("Interview reviewed");
});

test("record two offers and compare them side by side @mobile", async ({ page }) => {
  await applied(page);
  const url = page.url();
  const offer = page.getByRole("region", { name: "Offer", exact: true });
  await offer.getByText("Record an offer").click();
  const form = offer.getByRole("form", { name: "Record an offer" });
  await form.getByLabel("Pay offered").fill("850000");
  await form.getByRole("button", { name: "Save offer" }).click();
  await expect(page.locator(".notice--error")).toContainText("which currency");
  await expect(form.getByLabel("Pay offered")).toHaveValue("850000");
  await form.getByLabel("Currency").fill("ngn");
  await form.getByLabel("Paid", { exact: true }).selectOption("month");
  await form.getByLabel("Answer it by").fill("2030-02-01");
  await form.getByLabel("Negotiation and other private notes").fill("Ask about relocation");
  await expectAccessible(page);
  await form.getByRole("button", { name: "Save offer" }).click();
  await expect(offer).toContainText("NGN 850,000 per month");
  await expect(offer).toContainText("NGN 10,200,000");
  await expect(page.getByLabel("Current status")).toHaveValue("offer");
  await expect(page.getByRole("region", { name: "What is next" })).toContainText(
    "Answer the offer by 1 Feb 2030",
  );

  await page.goto("/applications/new");
  await page.getByLabel("Company *").fill("Globex");
  await page.getByLabel("Job title *").fill("Designer");
  await page.getByRole("button", { name: "Add application" }).click();
  await expect(page).toHaveURL(/\/applications\/[0-9a-f-]{36}$/);
  await offer.getByText("Record an offer").click();
  await form.getByLabel("Pay offered").fill("30");
  await form.getByLabel("Currency").fill("USD");
  await form.getByLabel("Paid", { exact: true }).selectOption("hour");
  await form.getByRole("button", { name: "Save offer" }).click();
  await offer.getByRole("link", { name: "Compare your offers" }).click();
  await expect(page).toHaveURL(/\/applications\/offers$/);
  const table = page.getByRole("region", { name: "Your offers" });
  await expect(table.getByRole("columnheader")).toHaveCount(2);
  await expect(table.getByRole("row", { name: /^Pay per year/ })).toContainText("Not recorded");
  await expect(page.getByText("SCREED does not convert them")).toBeVisible();
  await expectAccessible(page);

  await page.goto("/dashboard");
  await expect(page.getByText(/Answer the offer from/).first()).toBeVisible();

  await page.goto(url);
  page.on("dialog", (dialog) => dialog.accept());
  await offer.getByText("Change the offer").click();
  await offer.getByRole("button", { name: "Delete offer" }).click();
  await expect(offer).toContainText("No offer recorded");
});

test("a reminder Telegram did not take is shown and can be sent again", async ({ page }) => {
  await applied(page);
  const reminders = page.getByRole("region", { name: "Reminders", exact: true });
  await reminders.getByText("Set a custom reminder").click();
  await reminders.getByLabel("Remind me at").fill("2030-03-04T10:30");
  await reminders.getByLabel("Note").fill("undelivered"); // the mock's word for a failed one
  await reminders.getByRole("button", { name: "Add reminder" }).click();
  await expect(reminders).toContainText("not delivered");
  await page.goto("/dashboard");
  await page
    .getByRole("link", { name: /A reminder may not have reached you|See the reminder/ })
    .first()
    .click();
  await reminders.getByRole("button", { name: "Send again" }).click();
  await expect(reminders).toContainText("pending");
  await expect(reminders.getByRole("button", { name: "Send again" })).toHaveCount(0);
});
