import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, jobId, mock, signIn, open, cutOff } from "./helpers";

test.beforeEach(() => mock("reset"));

const call = (page: Page, path: string, method: string, body?: unknown) =>
  page.evaluate(
    async ([path, method, body]) => {
      const response = await fetch(`/api/proxy/${path}`, {
        method: method as string,
        headers: { "Content-Type": "application/json", "X-Screed-CSRF": "1" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      return response.status === 204 ? null : response.json();
    },
    [path, method, body] as const,
  );

const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

test("guided setup shows real progress and can be left and resumed @mobile", async ({ page }) => {
  await signIn(page, "ada@example.com", "/onboarding");
  const progress = page.getByText(/\d of 5 required steps done/);
  await expect(progress).toHaveText("1 of 5 required steps done");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Introduce yourself");
  await expect(page.getByText("Step 2 of 7")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("textbox", { name: "Headline" }).fill("Backend engineer");
  await page.getByRole("textbox", { name: "Summary" }).fill("I build reliable payment systems.");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(progress).toHaveText("2 of 5 required steps done");

  // Leaving and returning starts at the next unfinished required step.
  await page.getByRole("link", { name: "Finish later" }).click();
  await page.waitForURL("**/dashboard");
  await expect(page.getByText("2 of 5 steps done")).toBeVisible();
  await page.getByRole("link", { name: "Continue setup" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Add your experience and education",
  );
});

test("the theme choice applies at once and is kept on the next page", async ({ page }) => {
  await signIn(page);
  await open(page, "Account");
  const theme = page.getByRole("group", { name: "Theme" });
  await theme.getByRole("button", { name: "Dark theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.goto("/jobs");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await open(page, "Account");
  await theme.getByRole("button", { name: "Match device theme" }).click();
  await page.goto("/jobs");
  await expect(page.locator("html")).not.toHaveAttribute("data-theme", /.+/);
});

test("the theme choice cookie is set only on request, as the privacy notice says", async ({
  page,
}) => {
  const theme = async () =>
    (await page.context().cookies()).find((cookie) => cookie.name === "screed_theme");
  await signIn(page);
  await page.goto("/dashboard");
  expect(await theme()).toBeUndefined();

  await open(page, "Account");
  await page.getByRole("button", { name: "Dark theme" }).click();
  const year = 365 * 86_400;
  const cookie = (await theme())!;
  expect(cookie).toMatchObject({ value: "dark", path: "/", sameSite: "Lax" });
  expect(cookie.expires - Date.now() / 1000).toBeGreaterThan(year - 3600);
  expect(cookie.expires - Date.now() / 1000).toBeLessThanOrEqual(year + 5);

  await page.getByRole("button", { name: "Match device theme" }).click();
  expect(await theme()).toBeUndefined();

  // Every cookie the browser holds is named in the notice.
  await page.goto("/privacy");
  const notice = page.getByRole("region", { name: "Cookies and browser storage" });
  await expect(notice).toContainText("screed_theme");
  for (const { name } of await page.context().cookies()) await expect(notice).toContainText(name);
  await expectAccessible(page);
});

test("stage labels stay inside their slanted segments on small phones", async ({ page }) => {
  await signIn(page);
  await call(page, "me/applications", "POST", { company_name: "Globex", job_title: "Designer" });
  for (const width of [320, 360, 390]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/dashboard");
    await expect(page.locator(".stage-strip__open a")).toHaveCount(6);
    const room = await page.locator(".stage-strip__open a").evaluateAll((links) =>
      links.map((link) => {
        const box = link.getBoundingClientRect();
        const slant = parseFloat(getComputedStyle(link, "::before").getPropertyValue("--slant"));
        // The label is the link's own text; the count sits in an element above it.
        const label = [...link.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE);
        const range = document.createRange();
        range.setStartBefore(label[0]!);
        range.setEndAfter(label.at(-1)!);
        const text = range.getBoundingClientRect();
        // The right edge moves in by the slant between the top and the bottom.
        return box.right - slant * ((text.bottom - box.top) / box.height) - text.right;
      }),
    );
    for (const space of room) expect(space, `at ${width}px`).toBeGreaterThanOrEqual(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  }
});

test("both theme switches on the More page show the same choice", async ({ page }) => {
  await signIn(page);
  await page.goto("/more");
  await page.locator(".sidebar__foot summary").click();
  const dark = page.getByRole("button", { name: "Dark theme" });
  await expect(dark).toHaveCount(2);
  await dark.first().click();
  for (const button of await dark.all())
    await expect(button).toHaveAttribute("aria-pressed", "true");
});

test("a focused checkbox has an outline, not only a shadow Safari does not draw", async ({
  page,
}) => {
  await signIn(page);
  await page.goto("/notifications");
  const box = page.locator('input[type="checkbox"]').first();
  for (let i = 0; i < 40 && !(await box.evaluate((el) => el === document.activeElement)); i++) {
    await page.keyboard.press("Tab");
  }
  await expect(box).toBeFocused();
  // Drawn on the box itself or, in option lists, on the label around it.
  const outlined = await box.evaluate((el) =>
    [el, el.closest("label")!].some((node) => getComputedStyle(node).outlineStyle === "solid"),
  );
  expect(outlined).toBe(true);
});

test("alert settings load cleanly when the browser knows other time zones", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  // Firefox and Safari list different names from the server.
  await page.addInitScript(() => {
    Intl.supportedValuesOf = () => ["Africa/Lagos", "Asia/Kolkata"];
  });
  await signIn(page);
  await page.goto("/notifications");
  await expect(page.locator("#timezones option")).toHaveCount(2);
  expect(errors).toEqual([]);
});

test("active filters are listed and can be removed one at a time", async ({ page }) => {
  await page.goto("/jobs?q=engineer&work_mode=remote");
  const chips = page.getByRole("list", { name: "Active filters" });
  await expect(chips.getByRole("listitem")).toHaveCount(2);
  await chips.getByRole("link", { name: /Remote/ }).click();
  await expect(page).toHaveURL(/q=engineer/);
  await expect(page).not.toHaveURL(/work_mode/);
  await expect(page.getByLabel("Keywords")).toHaveValue("engineer");
});

test("a search can be saved, muted, opened again and deleted", async ({ page }) => {
  await signIn(page, "ada@example.com", "/jobs?q=engineer&work_mode=remote");
  await page.getByLabel("Name for this search").fill("Remote engineering");
  await page.getByRole("button", { name: "Save search" }).click();
  await expect(page.getByText(/Search saved/)).toBeVisible();

  await page.goto("/searches");
  const alerts = page.getByRole("checkbox", { name: "Alerts" });
  await expect(alerts).toBeChecked();
  await expectAccessible(page);
  await alerts.uncheck();
  await expect(page.getByRole("status")).toHaveText("Alerts off for “Remote engineering”.");
  await page.reload();
  await expect(alerts).not.toBeChecked();
  await page.getByRole("link", { name: "Remote engineering" }).click();
  await expect(page).toHaveURL(/q=engineer/);
  await page.goto("/searches");
  await page.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByText("No saved searches yet")).toBeVisible();
});

test("a search in the command menu reaches pages, jobs and your own applications", async ({
  page,
}) => {
  await signIn(page);
  await call(page, "me/applications", "POST", {
    company_name: "Hooli Example",
    job_title: "Staff Engineer",
    status: "applied",
  });
  await page.keyboard.press("Control+k");
  const menu = page.getByRole("dialog");
  await expect(menu).toBeVisible();
  await page.keyboard.type("hooli");
  await expect(menu.getByText("Staff Engineer, Hooli Example")).toBeVisible();
  await expect(menu.getByText("Search jobs for “hooli”")).toBeVisible();
  await expectAccessible(page);
  await page.keyboard.press("Enter");
  await page.waitForURL(/\/applications\/[0-9a-f-]{36}$/);

  await page.keyboard.press("Control+k");
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
});

test("a filter panel in a search closes with Escape and gives focus back", async ({ page }) => {
  await page.goto("/jobs");
  await open(page, "Seniority");
  const senior = page.getByRole("checkbox", { name: "Senior" });
  await senior.check();
  await page.keyboard.press("Escape");
  await expect(senior).toBeHidden();
  await expect(page.locator("summary", { hasText: "Seniority" })).toBeFocused();
});

test("an application lights up its side of the career map and its stage", async ({ page }) => {
  await signIn(page);
  const map = page.getByRole("region", { name: "Career map" });
  await expect(map).toContainText("0 of 6 areas in place");
  await call(page, "me/applications", "POST", {
    company_name: "Hooli Example",
    job_title: "Staff Engineer",
    status: "interview",
  });
  await page.reload();
  await expect(map).toContainText("1 of 6 areas in place");
  await expect(
    map.getByRole("link", { name: /Applications \(in place\).*1 tracked/ }),
  ).toBeVisible();
  await expect(map.getByRole("link", { name: /Interview prep \(not yet\)/ })).toBeVisible();

  const stages = page.getByRole("list", { name: "Applications by stage" });
  await stages.getByRole("link", { name: "1 Interview" }).click();
  await expect(page).toHaveURL(/status=interview/);
  await expect(page.getByRole("link", { name: "Staff Engineer" })).toBeVisible();
});

test("an application moves between stages by drag and by keyboard", async ({ page }) => {
  await signIn(page);
  await call(page, "me/applications", "POST", { company_name: "Globex", job_title: "Designer" });
  await page.goto("/applications");
  const card = page.locator(".app-card", { hasText: "Designer" });
  const status = page.getByLabel("Status of Designer at Globex");
  await expect(status).toHaveValue("applied");
  await card.dragTo(page.locator('.board__col[data-stage="assessment"]'));
  await expect(status).toHaveValue("assessment");
  await expect(page.getByText("Designer moved to Assessment.")).toBeVisible();
  await status.focus();
  await status.selectOption("interview");
  await expect(page.getByText("Designer moved to Interview.")).toBeVisible();
  await expect(status).toBeFocused();
  // Both moves reached the API, not only the screen.
  await page.reload();
  await expect(status).toHaveValue("interview");
});

test("a late refresh from one move does not undo the next", async ({ page }) => {
  await signIn(page);
  await call(page, "me/applications", "POST", { company_name: "Globex", job_title: "Designer" });
  await page.goto("/applications");
  const status = page.getByLabel("Status of Designer at Globex");
  // Hold the first refresh until the second move is on its way to the API.
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  let refreshes = 0;
  await page.route(/\/applications\?.*_rsc=/, async (route) => {
    if (route.request().headers()["next-router-prefetch"]) return route.continue();
    refreshes += 1;
    if (refreshes > 1) return route.continue();
    const response = await route.fetch();
    await held;
    await route.fulfill({ response });
  });
  let finish = () => {};
  const saving = new Promise<void>((resolve) => (finish = resolve));
  await status.focus();
  await status.selectOption("assessment");
  await expect(page.getByText("Designer moved to Assessment.")).toBeVisible();
  await expect.poll(() => refreshes).toBe(1);
  await page.route("**/me/applications/*", async (route) => {
    await saving;
    await route.continue();
  });
  await status.selectOption("interview");
  release();
  await page.waitForTimeout(500);
  await expect(status).toHaveValue("interview");
  await expect(status).toBeFocused();
  finish();
  await expect(page.getByText("Designer moved to Interview.")).toBeVisible();
  await expect.poll(() => refreshes).toBeGreaterThan(1);
  await expect(status).toHaveValue("interview");
  await expect(status).toBeFocused();
});

test("every action on a job stays on screen and apart on small phones", async ({ page }) => {
  await signIn(page);
  const app = await call(page, "me/applications", "POST", { job_id: jobId(1) });
  const bar = page.getByRole("group", { name: "Actions for this job" });
  // The longest status, then a job that is not tracked yet.
  await call(page, `me/applications/${app.id}`, "PATCH", { status: "assessment" });
  for (const width of [320, 360, 390]) {
    await page.setViewportSize({ width, height: 640 });
    for (const [id, tracking] of [
      [1, "Assessment"],
      [2, "Track"],
    ] as const) {
      await page.goto(`/jobs/${jobId(id)}`);
      const controls = [
        bar.getByRole("link", { name: /^Apply/ }),
        bar.getByRole("button", { name: /^Save/ }),
        bar.locator("a, button", { hasText: tracking }),
        bar.locator("summary"),
      ];
      let edge = 0;
      for (const control of controls) {
        const box = (await control.boundingBox())!;
        expect(box.x, `${width}px, job ${id}`).toBeGreaterThanOrEqual(edge);
        edge = box.x + box.width;
      }
      expect(edge).toBeLessThanOrEqual(width);
      const shortened = await controls[2]!
        .locator("> span")
        .evaluate((el) => el.scrollWidth - el.clientWidth);
      expect(shortened, `${width}px, "${tracking}" is cut short`).toBeLessThanOrEqual(0);
      await bar.locator("summary").click();
      await expect(bar.getByRole("button", { name: "Report a problem" })).toBeInViewport({
        ratio: 1,
      });
    }
  }
});

/** A populated account, so the checks below see real content and not empty states. */
async function populate(page: Page): Promise<string[]> {
  await call(page, "me/profile", "PATCH", { display_name: "Ada Obi", headline: "Engineer" });
  await call(page, "me/profile/experience", "POST", {
    title: "Software Engineer",
    company: "Example Ltd",
    start_date: "2021-03-01",
  });
  await call(page, "me/profile/skills", "POST", { name: "Python" });
  await call(page, "me/preferences", "POST", {
    name: "Backend roles",
    criteria: { titles: ["Backend Engineer"] },
    make_default: true,
  });
  await call(page, `me/saved-jobs/${jobId(1)}`, "PUT");
  await call(page, "me/saved-searches", "POST", { name: "Engineering", query: { q: "engineer" } });
  const soon = new Date(Date.now() + 3 * 86_400_000).toISOString();
  const app = await call(page, "me/applications", "POST", { job_id: jobId(1) });
  await call(page, `me/applications/${app.id}/interviews`, "POST", {
    scheduled_at: soon,
    kind: "technical",
  });
  await call(page, `me/applications/${app.id}/contacts`, "POST", { name: "Grace", phone: "1234" });
  const logged = await call(page, `me/applications/${app.id}/activity`, "POST", {
    kind: "email",
    direction: "received",
    note: "Asked for my notice period",
  });
  const entry = logged.events.find((e: { kind: string }) => e.kind === "email");
  await call(page, `me/applications/${app.id}/events/${entry.id}/correct`, "POST", {
    retracted: true,
  });
  await call(page, `me/applications/${app.id}/vacancy`, "PATCH", {
    salary_text: "5 000 a month",
    requirements: ["Python", "Three years of experience"],
  });
  // An application with everything in it: a round that is over, a message, an offer.
  const past = new Date(Date.now() - 2 * 86_400_000).toISOString();
  const won = await call(page, "me/applications", "POST", {
    company_name: "Globex",
    job_title: "Data Engineer",
    applied_on: "2026-11-02",
  });
  await call(page, `me/applications/${won.id}/interviews`, "POST", {
    scheduled_at: past,
    kind: "video",
    round: 1,
    label: "First talk with the team",
    timezone: "Pacific/Auckland",
  });
  await call(page, `me/applications/${won.id}/follow-up`, "POST", {
    outcome: "sent",
    unplanned: true,
    channel: "email",
  });
  await call(page, `me/applications/${won.id}/follow-up/draft`, "PUT", {
    subject: "Data Engineer application",
    body: "Hello,\n\nThank you for the talk.",
  });
  await call(page, `me/applications/${won.id}/reminders`, "POST", {
    remind_at: past,
    note: "undelivered",
  });
  await call(page, `me/applications/${won.id}/offer`, "PUT", {
    amount: "850000",
    currency: "NGN",
    pay_period: "month",
    respond_by: soon.slice(0, 10),
    benefits: "Health insurance for the family, 25 days of leave",
  });
  await call(page, `me/applications/${app.id}/offer`, "PUT", {
    amount: "62000.50",
    currency: "USD",
    pay_period: "year",
  });
  const capture = await call(page, "me/captures", "POST", {
    url: "https://boards.example.com/a-long-path/that-has-to-wrap-on-a-narrow-phone/1234567890",
    text: "Job title: Analyst\nCompany: Initech\nPay: 5 000",
  });
  const plan = await call(page, "me/prep/plans", "POST", { application_id: app.id });
  await call(page, `me/prep/plans/${plan.id}/notes`, "POST", {
    kind: "research",
    text: "They opened an office in Abuja",
    source_url: "https://news.example.com/a-long-path/that-has-to-wrap-on-a-narrow-phone/1234567",
    found_on: "2026-12-01",
  });
  const answer = await call(page, "me/prep/answers", "POST", {
    title: "Migration",
    situation: "An old system.",
    action: "I planned the move.",
  });
  const doc = await call(page, "me/documents", "POST", { kind: "resume", application_id: app.id });
  return [
    `/applications/${app.id}`,
    `/applications/${won.id}`,
    `/applications/capture/${capture.id}`,
    `/prep/${plan.id}`,
    `/prep/answers/${answer.id}`,
    `/documents/${doc.id}`,
  ];
}

const PAGES = [
  "/dashboard",
  "/onboarding?step=connect",
  "/onboarding?step=resume",
  "/onboarding?step=targets",
  "/onboarding?step=alerts",
  "/matches",
  "/jobs?q=engineer",
  `/jobs/${jobId(1)}`,
  "/saved",
  "/searches",
  "/applications",
  "/applications?view=list",
  "/applications/new",
  "/applications?view=timeline",
  "/applications/calendar",
  "/applications/offers",
  "/applications/analytics",
  "/prep",
  "/prep/answers",
  "/prep/answers/new",
  "/prep/practice",
  "/documents",
  "/profile",
  "/profile/resume",
  "/profile/experience",
  "/profile/skills",
  "/profile/preferences",
  "/profile/insights",
  "/preferences",
  "/notifications",
  "/account",
  "/telegram",
  "/more",
];

for (const [name, width, colorScheme, part] of [
  ["desktop, light", 1360, "light", 0],
  ["desktop, light", 1360, "light", 1],
  ["desktop, dark", 1360, "dark", 0],
  ["desktop, dark", 1360, "dark", 1],
  ["phone at 320px, light", 320, "light", 0],
  ["phone at 320px, light", 320, "light", 1],
  ["phone at 320px, dark", 320, "dark", 0],
  ["phone at 320px, dark", 320, "dark", 1],
] as const) {
  test(`every workspace page is accessible and fits: ${name}, part ${part + 1}`, async ({
    page,
  }) => {
    test.setTimeout(90_000);
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await page.setViewportSize({ width, height: 800 });
    await signIn(page);
    const own = await populate(page);
    for (const path of [...PAGES, ...own].filter((_, i) => i % 2 === part)) {
      await test.step(path, async () => {
        const response = await page.goto(path);
        expect(response?.status(), path).toBe(200);
        await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
        expect(await overflow(page), `${path} scrolls sideways`).toBeLessThanOrEqual(0);
        expect(await cutOff(page), `${path} cuts off a control`).toEqual([]);
        await expectAccessible(page);
      });
    }
  });
}
