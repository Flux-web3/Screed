import { afterEach, describe, expect, it, vi } from "vitest";

import { isOffered, unavailable } from "@/lib/availability";
import { postedWithin } from "@/lib/search";

type State = Parameters<typeof isOffered>[0];
const job = (availability: string, status = "open") => ({ availability, status }) as State;

describe("a job that is no longer offered", () => {
  it("is never presented as open", () => {
    expect(isOffered(job("active"))).toBe(true);
    for (const state of ["closed", "aged_out", "undated"])
      expect(isOffered(job(state))).toBe(false);
  });
  it("says so in words", () => {
    expect(unavailable(job("active"))).toBeNull();
    expect(unavailable(job("active", "possibly_stale"))).toBe("May be closed");
    expect(unavailable(job("closed", "closed"))).toBe("Closed");
    // Older than 30 days, whatever the source still says about it.
    expect(unavailable(job("aged_out"))).toBe("No longer active");
    expect(unavailable(job("undated", "possibly_stale"))).toBe("No longer active");
  });
});

it("a date-posted choice is one of the offered ones, or none", () => {
  for (const [raw, days] of [
    ["7", 7],
    ["30", 30],
    ["31", null],
    ["90", null],
    ["", null],
    [undefined, null],
  ] as const)
    expect(postedWithin({ posted_within_days: raw })).toBe(days);
});
