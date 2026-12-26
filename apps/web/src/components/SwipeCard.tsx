"use client";

import { useRef, type PointerEvent, type ReactNode } from "react";

import { swipeDirection, swipeResult, type Sample } from "@/lib/swipe";

import { Icon } from "./Icon";

/** The left edge of the screen belongs to the browser's own "back" swipe. */
const EDGE = 24;
const AWAY_MS = 160;

/**
 * A card that follows the finger: left clears it, right opens it. Only a second way to do
 * what the buttons on the card do, so a mouse, a keyboard and a screen reader lose nothing.
 */
export function SwipeCard({
  canClear,
  onLeft,
  onRight,
  children,
}: {
  /** Visitors have no list to clear: for them the card does not move to the left. */
  canClear: () => boolean;
  /** Returns false when nothing was done, so the card comes back. */
  onLeft: () => boolean;
  onRight: () => void;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const start = useRef<(Sample & { id: number }) | null>(null);
  const dragging = useRef(false);
  /** The press that ends a swipe is not a press on what lies under the finger. */
  const swiped = useRef(false);

  const fade = useRef<ReturnType<typeof setTimeout>>(undefined);

  const move = (x: number, animate: boolean) => {
    if (!card.current || !box.current) return;
    card.current.style.transition = animate ? `transform ${AWAY_MS}ms ease-out` : "none";
    card.current.style.transform = x ? `translateX(${x}px)` : "";
    clearTimeout(fade.current);
    if (x) box.current.dataset.swipe = x < 0 ? "left" : "right";
    // What lies under the card goes once the card is back over it.
    else fade.current = setTimeout(() => delete box.current?.dataset.swipe, AWAY_MS);
  };
  const rest = () => {
    start.current = null;
    dragging.current = false;
    swiped.current = false;
    move(0, true);
  };

  const down = (event: PointerEvent) => {
    swiped.current = false;
    if (event.pointerType === "mouse" || !event.isPrimary || event.clientX < EDGE) return;
    if ((event.target as Element).closest("input, select, textarea")) return;
    start.current = {
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      t: event.timeStamp,
    };
  };
  const drag = (event: PointerEvent) => {
    const from = start.current;
    if (!from || event.pointerId !== from.id) return;
    const dx = event.clientX - from.x;
    if (!dragging.current) {
      const direction = swipeDirection(dx, event.clientY - from.y);
      if (direction === "undecided") return;
      if (direction === "scroll") {
        start.current = null;
        return;
      }
      dragging.current = true;
      swiped.current = true;
      box.current?.setPointerCapture(from.id);
    }
    move(dx < 0 && !canClear() ? 0 : dx, false);
  };
  const up = (event: PointerEvent) => {
    const from = start.current;
    if (!from || event.pointerId !== from.id) return;
    const width = box.current?.offsetWidth ?? 0;
    const result = dragging.current
      ? swipeResult(event.clientX - from.x, event.timeStamp - from.t, width)
      : null;
    start.current = null;
    dragging.current = false;
    if (result === "left" && canClear()) {
      move(-width, true);
      setTimeout(() => {
        if (!onLeft()) move(0, true);
      }, AWAY_MS);
    } else {
      move(0, true);
      if (result === "right") {
        swiped.current = false; // Opening is itself a press on the link.
        onRight();
        swiped.current = true;
      }
    }
    // Only the press of this very swipe is dropped, not a later one from a keyboard.
    setTimeout(() => (swiped.current = false), 50);
  };

  return (
    <div
      ref={box}
      className="swipe"
      onPointerDown={down}
      onPointerMove={drag}
      onPointerUp={up}
      onPointerCancel={rest}
      onClickCapture={(event) => {
        if (!swiped.current) return;
        swiped.current = false;
        event.preventDefault();
        event.stopPropagation();
      }}
      // A held finger on a link would start the browser's own dragging of it.
      onDragStart={(event) => {
        if (start.current) event.preventDefault();
      }}
    >
      <div className="swipe__under" aria-hidden="true">
        <span>Open</span>
        <span>
          <Icon name="close" small /> Hide
        </span>
      </div>
      <div ref={card} className="swipe__card">
        {children}
      </div>
    </div>
  );
}
