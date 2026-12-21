import { describe, expect, it } from "vitest";

import { fieldValue, inputText, KINDS } from "@/lib/profile";
import { routeForStartParam } from "@/lib/telegram";

describe("profile helpers", () => {
  const lines = { name: "achievements", label: "Achievements", type: "lines" as const };
  const csv = { name: "skills_used", label: "Skills", type: "csv" as const };
  const text = { name: "title", label: "Title", type: "text" as const };

  it("turns form values into record fields without inventing content", () => {
    expect(fieldValue(lines, "  Built X \n\n Led Y ", false)).toEqual(["Built X", "Led Y"]);
    expect(fieldValue(csv, "Python, , SQL ", false)).toEqual(["Python", "SQL"]);
    expect(fieldValue({ ...text, type: "checkbox" as const }, null, true)).toBe(true);
    expect(fieldValue(text, "   ", false)).toBeNull();
  });

  it("round-trips list fields for editing", () => {
    expect(inputText(lines, ["a", "b"])).toBe("a\nb");
    expect(inputText(csv, ["a", "b"])).toBe("a, b");
    expect(inputText(text, null)).toBe("");
  });

  it("summarises records from their own fields only", () => {
    const experience = KINDS.find((k) => k.kind === "experience")!;
    expect(experience.summary({})).toBe("");
  });

  it("routes Mini App start parameters to profile pages", () => {
    expect(routeForStartParam("profile")).toBe("/profile");
    expect(routeForStartParam("resume")).toBe("/profile/resume");
    expect(routeForStartParam("insights")).toBe("/profile/insights");
  });
});
