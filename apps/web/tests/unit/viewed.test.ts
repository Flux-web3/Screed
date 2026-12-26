import { describe, expect, it, vi } from "vitest";

import { authAction } from "@/lib/client";
import {
  forgetViewed,
  markAllUnviewed,
  markViewed,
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
