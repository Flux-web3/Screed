import { describe, expect, it, vi } from "vitest";

import { authAction } from "@/lib/client";
import {
  forgetLabels,
  forgetViewed,
  markAllUnviewed,
  markNoneNotInterested,
  markNotInterested,
  markViewed,
  notInterestedHere,
  onNotInterestedChange,
  onViewedChange,
  viewedHere,
} from "@/lib/viewed";

describe("jobs opened in this tab", () => {
  it("are known until sign-out, and labels hear of each change", () => {
    const listener = vi.fn();
    const stop = onViewedChange(listener);
    expect(viewedHere("a")).toBeUndefined();
    markViewed("a", true);
    markViewed("b", true);
    markViewed("a", false);
    expect([viewedHere("a"), viewedHere("b")]).toEqual([false, true]);
    markAllUnviewed(["c"]);
    expect(["a", "b", "c", "d"].map(viewedHere)).toEqual([false, false, false, undefined]);
    expect(listener).toHaveBeenCalledTimes(4);
    forgetViewed();
    expect(viewedHere("a")).toBeUndefined();
    stop();
    markViewed("a", true);
    expect(listener).toHaveBeenCalledTimes(5);
    forgetViewed();
  });

  it("are forgotten on signing in or out, but not when that failed", async () => {
    const answer = vi.spyOn(globalThis, "fetch");
    markViewed("a", true);
    answer.mockResolvedValueOnce(new Response("{}", { status: 503 }));
    await expect(authAction("logout")).rejects.toThrow();
    expect(viewedHere("a")).toBe(true);
    for (const action of ["logout", "login"]) {
      markViewed("a", true);
      answer.mockResolvedValueOnce(new Response("{}"));
      await authAction(action);
      expect(viewedHere("a")).toBeUndefined();
    }
    answer.mockRestore();
  });
});

describe("jobs marked “Not interested” in this tab", () => {
  it("are separate from the opened ones", () => {
    const listener = vi.fn();
    const stop = onNotInterestedChange(listener);
    markViewed("a", true);
    expect(notInterestedHere("a")).toBeUndefined();
    markNotInterested("a", true);
    markViewed("a", false);
    expect([viewedHere("a"), notInterestedHere("a")]).toEqual([false, true]);
    expect(listener).toHaveBeenCalledTimes(1);
    markNoneNotInterested(["b"]);
    expect(["a", "b", "c"].map(notInterestedHere)).toEqual([false, false, undefined]);
    stop();
    forgetLabels();
    expect([viewedHere("a"), notInterestedHere("a")]).toEqual([undefined, undefined]);
  });

  it("leave a copy to the server when the other one changes", () => {
    markNotInterested("a", true);
    markNotInterested("b", true);
    expect(["a", "b"].map(notInterestedHere)).toEqual([true, true]);
    markNotInterested("copy of a", false);
    expect(["a", "copy of a"].map(notInterestedHere)).toEqual([undefined, false]);
    forgetLabels();
  });

  it("are forgotten on signing in or out", async () => {
    const answer = vi.spyOn(globalThis, "fetch");
    for (const action of ["logout", "login"]) {
      markNotInterested("a", true);
      answer.mockResolvedValueOnce(new Response("{}"));
      await authAction(action);
      expect(notInterestedHere("a")).toBeUndefined();
    }
    answer.mockRestore();
  });
});
