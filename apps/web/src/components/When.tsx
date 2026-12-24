"use client";

import { useSyncExternalStore } from "react";

import { dayMonth, formatDate, formatDateTime, relativeDateTime } from "@/lib/format";

/** The local calendar day as a date that formats as itself (dates format in UTC). */
function localDay(iso: string): string {
  const d = new Date(iso);
  return new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())).toISOString();
}

const never = () => () => {};
/** False on the server and for the first render, so both draw the same text. */
const useInBrowser = () =>
  useSyncExternalStore(
    never,
    () => true,
    () => false,
  );

/**
 * A moment, in the reader's own time zone and relative to today ("Tomorrow,
 * 14:30"). The server does not know the time zone, so it writes UTC and says so.
 */
export function When({
  iso,
  mid = false,
}: {
  iso: string | null | undefined;
  /** Inside a sentence, where "tomorrow" takes no capital. */
  mid?: boolean;
}) {
  const inBrowser = useInBrowser();
  if (!iso) return null;
  return (
    <time dateTime={iso} title={inBrowser ? (formatDateTime(iso) ?? undefined) : undefined}>
      {inBrowser ? relativeDateTime(iso, new Date(), mid) : formatDateTime(iso)}
    </time>
  );
}

/** The day of a moment, in the reader's own time zone. */
export function Day({ iso }: { iso: string }) {
  const inBrowser = useInBrowser();
  return <time dateTime={iso}>{formatDate(inBrowser ? localDay(iso) : iso)}</time>;
}

/** A small calendar leaf. A day without a time is the same everywhere (`dayOnly`). The full date is always written next to it. */
export function DateLeaf({ iso, dayOnly = false }: { iso: string; dayOnly?: boolean }) {
  const inBrowser = useInBrowser();
  const { day, month } = dayMonth(iso, inBrowser && !dayOnly ? undefined : "UTC");
  return (
    <div className="when" aria-hidden="true">
      <b>{day}</b>
      {month}
    </div>
  );
}
