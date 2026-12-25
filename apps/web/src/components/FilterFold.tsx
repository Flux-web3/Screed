"use client";

import { useId, useState, type ReactNode } from "react";

/** The filters of a search: one button on a phone, a row of controls elsewhere. */
export function FilterFold({ active, children }: { active: number; children: ReactNode }) {
  const body = useId();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className="button button--secondary filter-fold__button"
        aria-expanded={open}
        aria-controls={body}
        onClick={() => setOpen(!open)}
      >
        {active ? `Filters and sorting (${active})` : "Filters and sorting"}
      </button>
      <div
        id={body}
        className="search__filters filter-fold__body"
        data-open={open}
        onInvalidCapture={() => setOpen(true)}
      >
        {children}
      </div>
    </>
  );
}
