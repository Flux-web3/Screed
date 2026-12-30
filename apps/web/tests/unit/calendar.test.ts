import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CalendarItem } from "@/lib/api/types";
import { byDay, isMonth, shiftMonth, span, weeks } from "@/lib/calendar";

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
