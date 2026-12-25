"use client";

import { useEffect, useId, useState, type ReactNode } from "react";

import { Icon } from "./Icon";

/**
 * A part of a page that a phone shows closed, under its own heading, and a wide
 * screen always shows in full. Which one applies is decided in CSS, so nothing
 * jumps while the page loads, and without JavaScript everything is shown.
 */
export function Fold({
  id,
  title,
  hint,
  children,
  action,
  startOpen = false,
}: {
  /** The heading's id: what the section is labelled by and what links point to. */
  id?: string;
  title: ReactNode;
  /** One short fact for the closed state, e.g. a count or a date. Phones only. */
  hint?: ReactNode;
  children: ReactNode;
  /** A link or button beside the heading, for wide screens. */
  action?: ReactNode;
  /** Open on a phone too, for a section that is waiting for the user. */
  startOpen?: boolean;
}) {
  const own = useId();
  const body = `${own}-body`;
  const [open, setOpen] = useState(startOpen);

  // A link to this section opens it, on this page or from another one.
  useEffect(() => {
    if (!id) return;
    const follow = (event: MouseEvent) => {
      if ((event.target as Element).closest?.(`a[href$="#${id}"]`)) setOpen(true);
    };
    const arrived = requestAnimationFrame(() => {
      if (window.location.hash === `#${id}`) setOpen(true);
    });
    document.addEventListener("click", follow);
    return () => {
      cancelAnimationFrame(arrived);
      document.removeEventListener("click", follow);
    };
  }, [id]);

  const heading = (
    <h2 id={id} className="fold__head">
      <span className="fold__text">{title}</span>
      <button
        type="button"
        className="fold__button"
        aria-expanded={open}
        aria-controls={body}
        onClick={() => setOpen(!open)}
      >
        <span>{title}</span>
        {hint ? <span className="fold__hint">{hint}</span> : null}
        <Icon name="chevron" small />
      </button>
    </h2>
  );
  return (
    <>
      {action ? (
        <div className="section-head">
          {heading}
          {action}
        </div>
      ) : (
        heading
      )}
      {/* A field in here that stops the form from being sent must be visible. */}
      <div id={body} className="fold__body" data-open={open} onInvalidCapture={() => setOpen(true)}>
        {children}
      </div>
    </>
  );
}
