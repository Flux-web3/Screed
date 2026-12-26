/** Telling a swipe from a scroll or a press (pure; unit-tested). Distances in CSS pixels. */
export type Sample = { x: number; y: number; t: number };

const DECIDE = 10;
/** Far enough: a third of the card, within what a thumb reaches. */
const far = (width: number) => Math.min(140, Math.max(72, width / 3));
/** Or a short, fast one. */
const FLICK_DISTANCE = 48;
const FLICK_SPEED = 0.6;

/** Clearly sideways, or it is a scroll. Undecided until the finger has moved a little. */
export function swipeDirection(dx: number, dy: number): "swipe" | "scroll" | "undecided" {
  if (Math.abs(dy) > DECIDE && Math.abs(dy) >= Math.abs(dx) / 1.5) return "scroll";
  if (Math.abs(dx) > DECIDE && Math.abs(dx) > Math.abs(dy) * 1.5) return "swipe";
  return "undecided";
}

/** What a finished swipe asks for; `null` when it did not go far enough. */
export function swipeResult(dx: number, ms: number, width: number): "left" | "right" | null {
  const distance = Math.abs(dx);
  const flick = distance >= FLICK_DISTANCE && distance / Math.max(ms, 1) >= FLICK_SPEED;
  if (distance < far(width) && !flick) return null;
  return dx < 0 ? "left" : "right";
}
