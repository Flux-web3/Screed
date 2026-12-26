import { describe, expect, it } from "vitest";

import { swipeDirection, swipeResult } from "@/lib/swipe";

describe("swiping a card", () => {
  it("is not decided before the finger has moved a little", () => {
    expect(swipeDirection(6, 2)).toBe("undecided");
    expect(swipeDirection(-9, 9)).toBe("undecided");
  });
  it("leaves anything that is not clearly sideways to scrolling", () => {
    expect(swipeDirection(4, 30)).toBe("scroll");
    expect(swipeDirection(20, 20)).toBe("scroll");
    expect(swipeDirection(-30, 8)).toBe("swipe");
    expect(swipeDirection(30, -8)).toBe("swipe");
  });
  it("needs a third of the card, or a short fast flick", () => {
    expect(swipeResult(-60, 600, 360)).toBeNull();
    expect(swipeResult(-125, 900, 360)).toBe("left");
    expect(swipeResult(125, 900, 360)).toBe("right");
    expect(swipeResult(-60, 80, 360)).toBe("left");
    expect(swipeResult(30, 10, 360)).toBeNull();
    // Never farther than a thumb reaches, however wide the card is.
    expect(swipeResult(150, 900, 1000)).toBe("right");
  });
});
