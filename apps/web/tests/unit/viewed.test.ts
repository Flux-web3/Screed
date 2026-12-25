import { describe, expect, it, vi } from "vitest";

import { markOpened, markPutBack, onOpenedChange, openedJobs } from "@/lib/viewed";

describe("jobs opened in this tab", () => {
  it("are remembered until they are put back, and lists hear of it", () => {
    const listener = vi.fn();
    const stop = onOpenedChange(listener);
    markOpened("a");
    markOpened("b");
    expect([...openedJobs()]).toEqual(["a", "b"]);
    markPutBack(["a", "c"]);
    expect([...openedJobs()]).toEqual(["b"]);
    expect(listener).toHaveBeenCalledTimes(3);
    stop();
    markPutBack(["b"]);
    expect(listener).toHaveBeenCalledTimes(3);
    expect(openedJobs().size).toBe(0);
  });
});
