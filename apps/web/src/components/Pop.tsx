"use client";

import { useEffect, useRef, type ReactNode } from "react";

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
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    document.addEventListener("keydown", escape);
    return () => {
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
