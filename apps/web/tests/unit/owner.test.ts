import { describe, expect, it } from "vitest";

import { barLabel, comparison, ownerQuery, scaleTop, toBars, type OwnerDay } from "@/lib/owner";

const day = (index: number): OwnerDay => ({
  day: new Date(Date.UTC(2026, 0, 1 + index)).toISOString().slice(0, 10),
  registered: 1,
  clicks: index,
  visitors: 0,
});
const days = (count: number) => Array.from({ length: count }, (_, i) => day(i));

describe("owner's dashboard", () => {
  it("asks for a known period, chosen days, or 30 days", () => {
    expect(ownerQuery({ days: "7" }).toString()).toBe("days=7");
    expect(ownerQuery({ days: "8" }).toString()).toBe("days=30");
    expect(ownerQuery({}).toString()).toBe("days=30");
    expect(ownerQuery({ from: "2026-01-01", to: "2026-01-31" }).toString()).toBe(
      "first_day=2026-01-01&last_day=2026-01-31",
    );
    expect(ownerQuery({ from: "x", to: "2026-01-31" }).toString()).toBe("days=30");
  });

  it("draws a bar for every day, or for every week of a long period, and loses nothing", () => {
    expect(toBars(days(31), "clicks")).toHaveLength(31);
    const weeks = toBars(days(90), "registered");
    expect(weeks).toHaveLength(13);
    expect(weeks.map((w) => w.value)).toEqual([6, ...Array(12).fill(7)]);
    expect(weeks[0]!.from).toBe("2026-01-01");
    expect(weeks[12]!.to).toBe("2026-03-31");
    expect(barLabel(weeks[0]!)).toContain(" to ");
  });

  it("puts the top of the scale at or above the highest bar", () => {
    expect([0, 1, 5, 6, 10, 11, 21, 51, 100, 101].map(scaleTop)).toEqual([
      1, 1, 5, 10, 10, 20, 50, 100, 100, 200,
    ]);
  });

  it("compares in words, and says when there is nothing to compare with", () => {
    expect(comparison(5, 2, 7)).toBe("3 more than in the 7 days before (2)");
    expect(comparison(2, 5, 1)).toBe("3 fewer than by this time the day before (5)");
    expect(comparison(2, 2, 30)).toBe("The same as in the 30 days before");
    expect(comparison(2, null, 30)).toBe("No earlier figure to compare with yet");
  });
});
