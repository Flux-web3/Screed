"use client";

import { useEffect, useRef, type ReactNode } from "react";

/** The least distance between an open panel and the top or bottom of the screen. */
const EDGE = 8;
/** The same to its left and right: the margin the page has on a phone. A panel too wide for
 * it stands in the middle, with the same room on both sides. */
const SIDE = 16;

/**
 * Keeps an open panel on the screen, wherever its button is: moves it sideways, opens it on
 * the side that has room, and lets it scroll when neither side has enough. A panel that is
 * part of the page (the filters on a phone) is left where it is.
 */
function keepOnScreen(details: HTMLDetailsElement) {
  const panel = details.lastElementChild as HTMLElement;
  panel.style.translate = panel.style.maxHeight = panel.style.top = panel.style.bottom = "";
  if (!details.open || getComputedStyle(panel).position !== "absolute") return;
  const width = document.documentElement.clientWidth;
  const height = window.innerHeight;
  const bar = document.querySelector(".tabbar");
  const covered = bar && !bar.contains(details) ? bar.getBoundingClientRect().height : 0;
  const button = details.getBoundingClientRect();
  const gap = 6;
  const above = button.top - gap - EDGE;
  const below = height - covered - button.bottom - gap - EDGE;
  const wanted = panel.offsetHeight;
  // From the layout, not from the picture: the panel may still be moving into place.
  const around = panel.offsetParent!.getBoundingClientRect();
  const goesUp = around.top + panel.offsetTop < button.top;
  const up = goesUp ? wanted <= above || above >= below : wanted > below && above > below;
  if (up !== goesUp) {
    panel.style.top = up ? "auto" : `calc(100% + ${gap}px)`;
    panel.style.bottom = up ? `calc(100% + ${gap}px)` : "auto";
  }
  const room = Math.max(up ? above : below, 120);
  if (wanted > room) panel.style.maxHeight = `${room}px`;
  const left = around.left + panel.offsetLeft;
  const side = Math.max(0, Math.min(SIDE, (width - panel.offsetWidth) / 2));
  const shift = Math.min(Math.max(left, side), width - side - panel.offsetWidth) - left;
  if (shift) panel.style.translate = `${shift}px 0`;
}

/**
 * A control that opens a small panel. It is a plain <details>, so it works
 * without JavaScript; with it, Escape, a click elsewhere or tabbing out closes it.
 * A panel that covers nothing (the filters on a phone) stays open: closing it would
 * move the button being pressed away from the finger.
 */
export function Pop({
  label,
  children,
  className = "",
  panelClassName = "",
  active = false,
}: {
  label: ReactNode;
  children: ReactNode;
  className?: string;
  panelClassName?: string;
  active?: boolean;
}) {
  const box = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const away = (event: Event) => {
      const details = box.current;
      if (!details?.open || details.contains(event.target as Node)) return;
      if (getComputedStyle(details.lastElementChild!).position !== "static") details.open = false;
    };
    const escape = (event: KeyboardEvent) => {
      const details = box.current;
      if (event.key !== "Escape" || !details?.open) return;
      details.open = false;
      details.querySelector("summary")?.focus();
    };
    const place = () => {
      if (box.current) keepOnScreen(box.current);
    };
    const details = box.current;
    details?.addEventListener("toggle", place);
    window.addEventListener("resize", place);
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    document.addEventListener("keydown", escape);
    return () => {
      details?.removeEventListener("toggle", place);
      window.removeEventListener("resize", place);
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("focusin", away);
      document.removeEventListener("keydown", escape);
    };
  }, []);
  return (
    <details ref={box} className={`pop ${className}`.trim()} data-active={active}>
      <summary>{label}</summary>
      <div
        className={`pop__panel ${panelClassName}`.trim()}
        onClick={(event) => {
          // Choosing a link in a menu is done with it.
          if (box.current && (event.target as Element).closest("a")) box.current.open = false;
        }}
      >
        {children}
      </div>
    </details>
  );
}
