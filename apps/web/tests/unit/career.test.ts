import { describe, expect, it } from "vitest";

import type { ApplicationOverview, CareerDocument, PrepOverview } from "@/lib/api/types";
import { isoToZonedInput, money, zonedInputToIso } from "@/lib/applications";
import { careerMap } from "@/lib/career-map";
import { daysSince, relativeDateTime } from "@/lib/format";
import { agenda } from "@/lib/next-actions";
import type { Completeness } from "@/lib/profile";
import { applyTheme, contrastRatio, type TelegramWebApp } from "@/lib/telegram";

const KEYS = ["intro", "experience", "education", "skills", "targets", "where"];
const profile = (done: string[]) =>
  ({
    sections: KEYS.map((key) => ({
      key,
      label: key,
      done: done.includes(key),
      detail: `needs ${key}`,
      action: `/go/${key}`,
    })),
  }) as unknown as Completeness;
const none = { completeness: null, documents: null, applications: null, prep: null };
const by = (areas: ReturnType<typeof careerMap>, key: string) => areas.find((a) => a.key === key)!;

describe("career map", () => {
  it("claims nothing that could not be loaded", () => {
    const areas = careerMap(none);
    expect(areas).toHaveLength(6);
    expect(areas.every((a) => !a.done && a.detail === "Could not be loaded")).toBe(true);
  });

  it("needs every part of an area and points at the first gap", () => {
    const partly = careerMap({ ...none, completeness: profile(["intro", "education", "targets"]) });
    expect(by(partly, "profile")).toMatchObject({
      done: false,
      detail: "needs experience",
      href: "/go/experience",
    });
    expect(by(partly, "targets")).toMatchObject({ done: false, href: "/go/where" });
    expect(by(careerMap({ ...none, completeness: profile(KEYS) }), "profile").done).toBe(true);
  });

  it("counts real records only", () => {
    const areas = careerMap({
      ...none,
      documents: [{ status: "archived" }] as unknown as CareerDocument[],
      applications: { total: 1, archived: 1 } as unknown as ApplicationOverview,
      prep: {
        answers: 0,
        plans: [{ id: "p", progress: { tasks_done: 0, tasks_total: 5 } }],
      } as unknown as PrepOverview,
    });
    expect(by(areas, "documents").done).toBe(false);
    expect(by(areas, "applications")).toMatchObject({ done: true, detail: "2 tracked" });
    expect(by(areas, "prep").done).toBe(false); // a plan nobody has started is not preparation
  });
});

describe("dates", () => {
  const now = new Date(2026, 11, 23, 10, 0);
  it("names nearby days and adds the year only when it differs", () => {
    const at = (...v: [number, number, number, number, number]) => new Date(...v).toISOString();
    expect(relativeDateTime(at(2026, 11, 24, 14, 30), now)).toBe("Tomorrow, 14:30");
    expect(relativeDateTime(at(2026, 11, 24, 14, 30), now, true)).toBe("tomorrow, 14:30");
    expect(relativeDateTime(at(2026, 11, 28, 9, 0), now, true)).toBe("Mon 28 Dec, 09:00");
    expect(relativeDateTime(at(2030, 0, 5, 9, 0), now)).toContain("2030");
    expect(daysSince(at(2026, 11, 20, 9, 0), now)).toBe("3 days");
  });

  it("puts interviews and follow-ups in one list by date, overdue first", () => {
    const app = (id: string, at: string) => ({ id, next_follow_up_at: at, company_name: id });
    const items = agenda(
      {
        upcoming_interviews: [
          { id: "i", application_id: "a", scheduled_at: "2026-12-24T09:00:00Z", kind: "phone" },
        ],
        overdue_follow_ups: [app("late", "2026-12-20T09:00:00Z")],
        follow_ups_due_soon: [app("soon", "2026-12-26T09:00:00Z")],
        deadlines: [{ id: "closing", deadline_on: "2026-12-25", company_name: "c" }],
        suggested_follow_ups: [{ application_id: "quiet", on: "2026-12-27", company_name: "q" }],
        offers_to_answer: [
          { application_id: "won", respond_by: "2026-12-22", company_name: "w" },
          { application_id: "undated", respond_by: null, company_name: "u" },
        ],
      } as unknown as ApplicationOverview,
      now,
    );
    expect(items.map((i) => [i.applicationId, i.overdue])).toEqual([
      ["late", true],
      ["won", true],
      ["a", false],
      ["closing", false],
      ["soon", false],
      ["quiet", false],
    ]);
    expect(items[3]).toMatchObject({ kind: "deadline", on: "2026-12-25" });
  });
});

describe("an interview in another time zone", () => {
  it("reads the invitation's time in its own zone, summer and winter", () => {
    expect(zonedInputToIso("2026-07-01T10:00", "Europe/London")).toBe("2026-07-01T09:00:00.000Z");
    expect(zonedInputToIso("2026-12-01T10:00", "Europe/London")).toBe("2026-12-01T10:00:00.000Z");
    expect(zonedInputToIso("2026-12-01T10:00", "Asia/Kolkata")).toBe("2026-12-01T04:30:00.000Z");
    expect(zonedInputToIso("2027-01-01T01:00", "Pacific/Auckland")).toBe(
      "2026-12-31T12:00:00.000Z",
    );
  });

  it("stays right around a clock change", () => {
    // New York moves from UTC-5 to UTC-4 at 07:00 UTC on 8 March 2026.
    expect(zonedInputToIso("2026-03-08T01:30", "America/New_York")).toBe(
      "2026-03-08T06:30:00.000Z",
    );
    expect(zonedInputToIso("2026-03-08T03:30", "America/New_York")).toBe(
      "2026-03-08T07:30:00.000Z",
    );
  });

  it("shows the saved moment as it was typed, and refuses a zone that does not exist", () => {
    for (const zone of ["America/New_York", "Asia/Kolkata", "Africa/Lagos"])
      expect(isoToZonedInput(zonedInputToIso("2026-05-06T07:08", zone), zone)).toBe(
        "2026-05-06T07:08",
      );
    expect(zonedInputToIso("2026-05-06T07:08", "Mars/Base")).toBeNull();
    expect(zonedInputToIso("", "Europe/London")).toBeNull();
    // No zone means the reader's own.
    const own = zonedInputToIso("2026-05-06T07:08", null);
    expect(own).toBe(new Date("2026-05-06T07:08").toISOString());
  });
});

it("writes offered pay as it was entered, without converting it", () => {
  expect(money("850000", "NGN")).toBe("NGN 850,000");
  expect(money("62000.50", "USD")).toBe("USD 62,000.50");
  expect(money(0, null)).toBe("0");
});

it("uses Telegram's section colours as surfaces and checks text on both", () => {
  const set: Record<string, string> = {};
  const root = {
    dataset: {} as DOMStringMap,
    style: {
      setProperty: (k: string, v: string) => void (set[k] = v),
      removeProperty: (k: string) => void delete set[k],
    },
  } as unknown as HTMLElement;
  const themeParams = {
    bg_color: "#ffffff",
    secondary_bg_color: "#8a8a8a",
    section_bg_color: "#ffffff",
    text_color: "#555555",
  };
  applyTheme({ initData: "x", ready() {}, themeParams } as TelegramWebApp, root);
  expect(root.dataset.tgGrouped).toBe("true");
  expect(contrastRatio("#555555", "#ffffff")).toBeGreaterThan(4.5);
  // Readable on the sections but not on the page behind them, so it is not used.
  expect(set).toEqual({ "--tg-bg": "#8a8a8a", "--tg-surface": "#ffffff" });
});
