import { globSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type { ApplicationOverview, MatchSummary, PrepOverview } from "@/lib/api/types";
import { AREAS, areaFor, isWorkspace, sectionFor } from "@/lib/account-nav";
import { nextActions } from "@/lib/next-actions";
import { currentStep, neighbours, setupProgress, setupSteps } from "@/lib/onboarding";
import { activeFilters, describeSearch, jobQuery } from "@/lib/search";
import { contrastRatio } from "@/lib/telegram";
import { parseTheme } from "@/lib/theme";

const css = readFileSync(new URL("../../src/app/globals.css", import.meta.url), "utf8");

function tokens(from: string): Record<string, string> {
  const start = css.indexOf(from);
  if (start < 0) throw new Error(`No block in globals.css starts with ${from}`);
  const block = css.slice(start, css.indexOf("\n}", start));
  const found = [...block.matchAll(/--([\w-]+): (?:var\(--tg-[\w-]+, )?(#[0-9a-f]{6})\)?;/g)];
  return Object.fromEntries(found.map((m) => [m[1], m[2]]));
}

const light = tokens(":root {\n  color-scheme: light;");
const dark = { ...light, ...tokens(':root[data-theme="dark"]') };

describe.each([
  ["light", light],
  ["dark", dark],
])("%s theme", (_name, t) => {
  const ratio = (fg: string, bg: string) => contrastRatio(t[fg]!, t[bg]!);

  it.each(["text", "muted", "link"])("%s is readable on every surface (4.5:1)", (fg) => {
    for (const bg of ["bg", "surface", "surface-2"])
      expect(ratio(fg, bg), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
  });

  it("buttons and status badges keep readable text (4.5:1)", () => {
    for (const [fg, bg] of [
      ["on-primary", "primary"],
      ["on-primary", "primary-hover"],
      ["on-danger", "danger"],
      ["ok", "ok-soft"],
      ["warn", "warn-soft"],
      ["danger", "danger-soft"],
      ["danger", "surface"],
    ] as const)
      expect(ratio(fg, bg), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
  });

  it("control borders, focus rings and stage colours stand out (3:1)", () => {
    const stages = [
      "interested",
      "preparing",
      "applied",
      "assessment",
      "interview",
      "offer",
      "closed",
    ];
    for (const fg of ["line-strong", "signal", ...stages.map((s) => `stage-${s}`)])
      expect(ratio(fg, "surface"), fg).toBeGreaterThanOrEqual(3);
  });
});

it("both dark blocks (chosen and by system preference) hold the same palette", () => {
  expect(tokens(":root:not([data-theme])")).toEqual(tokens(':root[data-theme="dark"]'));
});

it("every class a component uses exists in the stylesheet", () => {
  const src = fileURLToPath(new URL("../../src/", import.meta.url));
  const known = new Set([...css.matchAll(/\.([a-zA-Z][\w-]*)/g)].map((m) => m[1]));
  const missing = globSync("**/*.tsx", { cwd: src }).flatMap((file) =>
    [...readFileSync(src + file, "utf8").matchAll(/className="([^"]+)"/g)]
      .flatMap((m) => m[1]!.split(/\s+/))
      .filter((name) => name && !known.has(name))
      .map((name) => `${file}: ${name}`),
  );
  expect(missing).toEqual([]);
});

it("a button never changes its text colour on hover, so it stays readable mid-transition", () => {
  const hovers = [...css.matchAll(/\.button[\w-]*:hover[^{]*\{([^}]*)\}/g)].map((m) => m[1]!);
  expect(hovers.length).toBeGreaterThan(3);
  for (const rules of hovers) expect(rules).not.toMatch(/(^|\s)color:/);
});

it("an unknown theme cookie falls back to the device theme", () => {
  expect([undefined, "", "blue", "light", "dark"].map(parseTheme)).toEqual([
    "system",
    "system",
    "system",
    "light",
    "dark",
  ]);
});

describe("workspace map", () => {
  it("puts every section inside its own area", () => {
    for (const area of AREAS)
      for (const section of area.sections) {
        expect(areaFor(section.href)?.key).toBe(area.key);
        expect(sectionFor(area, section.href)?.href).toBe(section.href);
      }
  });

  it("finds the most specific section for nested pages", () => {
    const at = (path: string) => sectionFor(areaFor(path)!, path)?.href;
    expect(at("/applications/analytics")).toBe("/applications/analytics");
    expect(at("/applications/calendar")).toBe("/applications/calendar");
    expect(at("/applications/123")).toBe("/applications");
    expect(at("/companies/1")).toBe("/jobs");
    expect(at("/preferences")).toBe("/profile/preferences");
    expect(areaFor("/jobsearch")).toBeNull();
  });

  it("keeps public pages and signed-out visitors out of the workspace", () => {
    expect(isWorkspace("/jobs", true)).toBe(true);
    expect(isWorkspace("/jobs", false)).toBe(false);
    expect(isWorkspace("/", true)).toBe(false);
    expect(isWorkspace("/login", true)).toBe(false);
  });
});

describe("setup steps", () => {
  const facts = (...done: string[]) => ({
    sections: done.map((key) => ({ key, done: true })),
    resumes: 0,
    alertsOn: false,
  });

  it("counts only required steps and resumes at the first unfinished one", () => {
    const steps = setupSteps(facts("intro", "experience"));
    // Experience alone does not finish the step: it also asks for education.
    expect(setupProgress(steps)).toEqual({ done: 2, total: 5, complete: false });
    expect(currentStep(steps).key).toBe("background");
    expect(currentStep(steps, "alerts").key).toBe("alerts");
    expect(currentStep(steps, "nonsense").key).toBe("background");
    expect(neighbours(steps, "connect").previous).toBeNull();
    expect(neighbours(steps, "alerts").next).toBeNull();
  });

  it("is complete without the optional steps", () => {
    const steps = setupSteps(
      facts("intro", "experience", "education", "skills", "targets", "where"),
    );
    expect(setupProgress(steps).complete).toBe(true);
    expect(currentStep(steps).key).toBe("alerts");
  });
});

describe("next actions", () => {
  const now = new Date("2026-12-01T09:00:00Z");
  const base = {
    applications: null,
    prep: null,
    profile: null,
    matching: null,
    hasPreferences: true,
    topMatch: null,
    now,
  };
  const interview = (scheduled_at: string) =>
    ({
      upcoming_interviews: [
        { id: "i1", application_id: "a1", company_name: "Globex", scheduled_at },
      ],
      overdue_follow_ups: [],
    }) as unknown as ApplicationOverview;
  const plan = (tasks_done: number) =>
    ({
      plans: [{ id: "p1", application_id: "a1", progress: { tasks_total: 4, tasks_done } }],
    }) as unknown as PrepOverview;

  it("says nothing when nothing is outstanding", () => {
    expect(nextActions(base)).toEqual([]);
  });

  it("puts a near interview first and counts the real tasks left", () => {
    const [first, second] = nextActions({
      ...base,
      hasPreferences: false,
      applications: interview("2026-12-03T10:00:00Z"),
      prep: plan(1),
    });
    expect(first?.href).toBe("/prep/p1");
    expect(first?.detail).toContain("3 preparation tasks left");
    expect(second?.key).toBe("targets");
  });

  it("leaves out interviews that are past, far away or fully prepared", () => {
    for (const [when, done] of [
      ["2026-11-30T10:00:00Z", 0],
      ["2026-12-20T10:00:00Z", 0],
      ["2026-12-03T10:00:00Z", 4],
    ] as const)
      expect(nextActions({ ...base, applications: interview(when), prep: plan(done) })).toEqual([]);
  });

  it("names a closing date within three days, and drafts that wait for a review", () => {
    const deadlines = (...days: string[]) =>
      ({
        upcoming_interviews: [],
        overdue_follow_ups: [],
        deadlines: days.map((d) => ({
          id: d,
          deadline_on: d,
          company_name: "Acme",
          job_title: "x",
        })),
      }) as unknown as ApplicationOverview;
    const applications = deadlines("2026-11-30", "2026-12-03", "2026-12-09");
    const actions = nextActions({ ...base, applications, captures: 2 });
    expect(actions.map((a) => a.key)).toEqual(["deadline-2026-12-03", "captures"]);
    expect(actions[0]?.title).toBe("Apply to Acme by 3 Dec 2026");
    expect(actions[1]?.title).toBe("Check 2 vacancies you added");
  });

  it("brings up offers, due suggestions, reviews and lost reminders, and nothing early", () => {
    const at = (application_id: string, more: object) => ({
      application_id,
      company_name: "Acme",
      job_title: "Engineer",
      ...more,
    });
    const applications = {
      upcoming_interviews: [],
      overdue_follow_ups: [],
      deadlines: [],
      offers_to_answer: [at("o", { respond_by: "2026-12-09" })],
      suggested_follow_ups: [
        at("now", { due: true, reason: "You applied on 2 Nov 2026." }),
        at("later", { due: false, reason: "Too early." }),
      ],
      interviews_to_review: [at("r", { id: "i9" })],
      undelivered_reminders: [at("u", {}), at("u2", {})],
    } as unknown as ApplicationOverview;
    const actions = nextActions({ ...base, applications });
    expect(actions.map((a) => a.key)).toEqual([
      "offer-o",
      "undelivered",
      "suggested-now",
      "review-i9",
    ]);
    expect(actions[0]?.detail).toContain("by 9 Dec 2026");
    expect(actions[2]).toMatchObject({
      detail: "You applied on 2 Nov 2026.",
      href: "/applications/now#follow-up",
    });
    expect(actions[1]?.title).toBe("2 reminders may not have reached you");
  });

  it("quotes the stored score of the top match", () => {
    const topMatch = { score: 72, job: { id: "j1", title: "Engineer" } } as unknown as MatchSummary;
    expect(nextActions({ ...base, topMatch })[0]?.detail).toContain("72 out of 100");
  });
});

describe("filters in words", () => {
  it("lists each filter with a link that removes only that one", () => {
    const query = jobQuery({
      q: "engineer",
      work_mode: ["remote", "hybrid"],
      salary_min: "1000",
      currency: "USD",
    });
    const filters = activeFilters(query);
    expect(filters.map((f) => f.text)).toEqual(
      expect.arrayContaining(["“engineer”", "Remote", "Hybrid", "From USD 1000"]),
    );
    expect(filters).toHaveLength(4);
    const remote = filters.find((f) => f.value === "remote")!;
    expect(remote.without).toContain("work_mode=hybrid");
    expect(remote.without).not.toContain("work_mode=remote");
    // Salary and its currency go together.
    expect(filters.find((f) => f.key === "salary_min")!.without).not.toContain("currency");
  });

  it("describes a saved search", () => {
    expect(
      describeSearch({ q: "nurse", work_modes: ["on_site"], salary_min: 5, currency: "NGN" }),
    ).toBe("“nurse”, on site, from NGN 5");
    expect(describeSearch({})).toBe("All open jobs");
  });
});
