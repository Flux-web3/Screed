import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// @ts-expect-error The mock is plain JavaScript; its answers are checked against the schemas.
import { handleApplications, handleCaptures } from "../mock-api/applications.mjs";
// @ts-expect-error The same for preparation.
import { handlePrep } from "../mock-api/prep.mjs";
import type { ApplicationEventOut, CalendarItem } from "@/lib/api/types";
import {
  ACTIVITY_LABELS,
  CONTACT_ROLE_LABELS,
  EMPLOYMENT_LABELS,
  EVENT_GROUPS,
  EVENT_LABELS,
  PERIOD_LABELS,
  WORK_MODE_LABELS,
  certainty,
  eventLabel,
  lines,
  originLabel,
} from "@/lib/applications";
import { byDay, isMonth, shiftMonth, span, weeks } from "@/lib/calendar";

import { openapi, schemaErrors } from "./openapi";

type Schema = { enum?: string[]; anyOf?: Schema[]; properties?: Record<string, Schema> };
const options = (name: string, field: string) => {
  const prop = (openapi.components.schemas as Record<string, Schema>)[name]!.properties![field]!;
  return (prop.enum ?? prop.anyOf!.find((s) => s.enum)!.enum)!.toSorted();
};

describe("words for what the API returns", () => {
  it.each([
    ["ActivityIn", "kind", ACTIVITY_LABELS],
    ["ContactIn", "role", CONTACT_ROLE_LABELS],
    ["CaptureConfirm", "work_mode", WORK_MODE_LABELS],
    ["CaptureConfirm", "employment_type", EMPLOYMENT_LABELS],
    ["CaptureConfirm", "salary_period", PERIOD_LABELS],
  ])("%s.%s has a label for every value", (name, field, labels) => {
    expect(Object.keys(labels).sort()).toEqual(options(name, field));
  });

  it("filters the timeline only by kinds that exist", () => {
    for (const { kinds } of Object.values(EVENT_GROUPS))
      for (const kind of kinds) expect(EVENT_LABELS[kind], kind).toBeDefined();
  });

  it("says who wrote or called", () => {
    const entry = (kind: string, details = {}) =>
      eventLabel({ kind, details } as unknown as ApplicationEventOut);
    expect(entry("email", { direction: "received" })).toBe("Email received");
    expect(entry("message", { direction: "sent" })).toBe("Message sent");
    expect(entry("call", { direction: "sent" })).toBe("You called them");
    expect(entry("email")).toBe("Email");
  });

  it("puts how sure a reading is in words, and never hides a guess", () => {
    expect(certainty(0.9)).toEqual({ label: "Read from the text", sure: true });
    expect(certainty(0.7).label).toContain("please check");
    expect(certainty(0.59).sure).toBe(false);
  });

  it("says where a saved value comes from", () => {
    expect(originLabel({ origin: "extracted" })).toContain("confirmed by you");
    expect(originLabel({ origin: "user", replaced: "x" })).toBe("changed by you");
    expect(originLabel({ origin: "user" })).toBe("entered by you");
    expect(originLabel(undefined)).toBe("");
  });

  it("reads one item per line, without bullets", () => {
    expect(lines("• Python\n\n - SQL \n3 years")).toEqual(["Python", "SQL", "3 years"]);
    expect(lines(null)).toEqual([]);
  });
});

describe.each(["Africa/Lagos", "America/Los_Angeles", "UTC"])("calendar in %s", (zone) => {
  beforeEach(() => void vi.stubEnv("TZ", zone));
  afterEach(() => void vi.unstubAllEnvs());

  it("lays a month out in whole weeks from Monday, also when the clocks change", () => {
    expect(weeks("2026-12")[0]).toEqual([
      "2026-11-30",
      "2026-12-01",
      "2026-12-02",
      "2026-12-03",
      "2026-12-04",
      "2026-12-05",
      "2026-12-06",
    ]);
    expect(weeks("2027-02")).toHaveLength(4);
    for (const month of ["2026-03", "2026-11", "2028-02"]) {
      const days = weeks(month).flat();
      expect(new Set(days).size).toBe(days.length);
      expect(days.filter((d) => d.startsWith(month)).at(-1)).toBe(
        { "2026-03": "2026-03-31", "2026-11": "2026-11-30", "2028-02": "2028-02-29" }[month],
      );
    }
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(["2026-13", "2026-1", null, "x"].some(isMonth)).toBe(false);
  });

  it("puts a moment on the reader's day and a plain date on its own day", () => {
    const { start } = span("2026-12");
    const days = byDay([
      { kind: "interview", at: start, on: null },
      { kind: "deadline", at: null, on: "2026-12-01" },
      { kind: "follow_up", at: new Date(Date.parse(start) - 1).toISOString(), on: null },
    ] as unknown as CalendarItem[]);
    expect(days.map(([day, items]) => [day, items.map((i) => i.kind)])).toEqual([
      ["2026-11-30", ["follow_up"]],
      ["2026-12-01", ["deadline", "interview"]],
    ]);
  });
});

describe("the mock workspace answers like the API", () => {
  it("for a capture, its application, activity, corrections and the calendar", () => {
    const user = {};
    // eslint-disable-next-line @typescript-eslint/no-explicit-any -- any answer, checked below
    let last: any;
    const send = (_status: number, body: unknown) => void (last = body);
    const fail = (status: number, detail: string) => {
      throw new Error(`${status} ${detail}`);
    };
    const app = (method: string, path: string, body?: unknown) => {
      const url = new URL(`http://x/v1/me/applications${path}`);
      handleApplications(user, method, url.pathname, url, body, send, fail);
      return last;
    };
    const check = (name: string, value: unknown) => expect(schemaErrors(name, value)).toEqual([]);

    const text = "Job title: Data Engineer\nCompany: Acme\nDeadline: 2030-01-05\nPay: 5 000";
    handleCaptures(user, "POST", "/v1/me/captures", { text }, {}, send, fail);
    const capture = last;
    check("CaptureOut", capture);
    const confirm = {
      job_title: "Data Engineer",
      company_name: "Acme",
      salary_text: "6 000",
      requirements: ["SQL"],
      deadline_on: "2030-01-05",
      status: "preparing",
    };
    check("CaptureConfirm", confirm);
    const path = `/v1/me/captures/${capture.id}/confirm`;
    handleCaptures(user, "POST", path, confirm, {}, send, fail);
    let detail = last;
    check("ApplicationDetail", detail);
    detail = app("POST", `/${detail.id}/contacts`, { name: "Grace", role: "recruiter" });
    detail = app("POST", `/${detail.id}/activity`, { kind: "email", direction: "received" });
    app("POST", `/${detail.id}/events/${detail.events[0]!.id}/correct`, { note: "x" });
    check("ApplicationDetail", app("PATCH", `/${detail.id}/vacancy`, { skills: ["SQL"] }));
    check("ActivityPage", app("GET", "/activity"));
    const month = "start=2030-01-01T00:00:00Z&end=2030-02-01T00:00:00Z";
    const calendar = app("GET", `/calendar?${month}`);
    expect(calendar.items).toHaveLength(1);
    check("Calendar", calendar);
    check("Overview", app("GET", "/overview"));
  });

  it("for follow-ups, interview rounds, offers and preparation", () => {
    const user = { profile: { version: 1 } };
    // eslint-disable-next-line @typescript-eslint/no-explicit-any -- any answer, checked below
    let last: any;
    const send = (_status: number, body: unknown) => void (last = body);
    const fail = (status: number, detail: string) => {
      throw new Error(`${status} ${detail}`);
    };
    const app = (method: string, path: string, body?: unknown) => {
      const url = new URL(`http://x/v1/me/applications${path}`);
      handleApplications(user, method, url.pathname, url, body, send, fail);
      return last;
    };
    const prep = (method: string, path: string, body?: unknown) => {
      const url = new URL(`http://x/v1/me/prep${path}`);
      handlePrep(user, method, url.pathname, url, body, send, fail);
      return last;
    };
    const check = (name: string, value: unknown) => expect(schemaErrors(name, value)).toEqual([]);
    const created = app("POST", "", {
      company_name: "Acme",
      job_title: "Engineer",
      applied_on: "2026-01-05",
    });
    const at = `/${created.id}`;
    expect(created.follow_up.state).toBe("suggested");
    check("ApplicationDetail", created);
    check("Overview", app("GET", "/overview"));
    check("ComposedMessage", app("GET", `${at}/follow-up/message`));
    const past = { scheduled_at: "2026-01-20T09:00:00Z", kind: "video", timezone: "Africa/Lagos" };
    check("InterviewIn", past);
    const round = app("POST", `${at}/interviews`, past).interviews[0];
    check("Overview", app("GET", "/overview"));
    app("PUT", `${at}/interviews/${round.id}/review`, { rating: 4, went_well: "Calm" });
    app("PUT", `${at}/follow-up/draft`, { subject: "Hi", body: "Hello" });
    check("ApplicationDetail", last);
    app("POST", `${at}/follow-up`, { outcome: "sent", unplanned: true, channel: "email" });
    app("POST", `${at}/activity`, { kind: "email", direction: "received" });
    app("PUT", `${at}/offer`, { amount: "100", currency: "USD", pay_period: "month" });
    expect(last.offer.yearly).toBe("1200");
    check("ApplicationDetail", last);
    app("GET", "/offers");
    check("OfferItem", last[0]);
    check("Overview", app("GET", "/overview"));

    const plan = prep("POST", "/plans", { application_id: created.id });
    expect(plan.listing.state).toBe("missing");
    check("PrepPlanDetailOut", plan);
    prep("POST", `/plans/${plan.id}/notes`, { kind: "ask", text: "Who would I work with?" });
    check("PrepNoteOut", last);
    check("PrepPlanDetailOut", prep("GET", `/plans/${plan.id}`));
  });
});
