import { describe, expect, it } from "vitest";

import { asNotes, categoryLabel, progressShare, progressText, RULES_NOTE } from "@/lib/prep";
import { routeForStartParam } from "@/lib/telegram";

describe("prep helpers", () => {
  it("reports checklist progress without dividing by zero", () => {
    expect(progressText({ tasks_done: 2, tasks_total: 5 })).toBe("2 of 5 tasks done");
    expect(progressShare({ tasks_done: 0, tasks_total: 0 })).toBe(0);
    expect(progressShare({ tasks_done: 1, tasks_total: 4 })).toBe(0.25);
  });

  it("labels categories and tolerates unexpected coaching payloads", () => {
    expect(categoryLabel("behavioural")).toMatch(/Behavioural/);
    expect(asNotes(null)).toEqual([]);
    expect(asNotes([{ criterion: "outcome" }])).toHaveLength(1);
  });

  it("says plainly that suggestions are rule-based", () => {
    expect(RULES_NOTE).toMatch(/not from AI/);
  });
});

describe("Mini App start parameters for preparation", () => {
  const id = "00000000-0000-4000-9a00-000000000001";
  it("routes plans, the overview and practice", () => {
    expect(routeForStartParam(`prep_${id}`)).toBe(`/prep/${id}`);
    expect(routeForStartParam("prep")).toBe("/prep");
    expect(routeForStartParam("offers")).toBe("/applications/offers");
    expect(routeForStartParam("practice")).toBe("/prep/practice");
  });
  it("ignores malformed plan ids", () => {
    expect(routeForStartParam("prep_../../admin")).not.toContain("admin");
  });
});
