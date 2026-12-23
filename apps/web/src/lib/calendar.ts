/** The calendar's days, in the reader's own time zone. A month is "2026-12", a day "2026-12-24". */
import type { CalendarItem } from "./api/types";

const two = (n: number) => String(n).padStart(2, "0");
const dayOf = (d: Date) => `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;

export const isMonth = (value: string | null | undefined): value is string =>
  /^20\d{2}-(0[1-9]|1[0-2])$/.test(value ?? "");
export const monthOf = (d: Date) => dayOf(d).slice(0, 7);
export const today = () => dayOf(new Date());

export function shiftMonth(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number) as [number, number];
  return monthOf(new Date(y, m - 1 + by, 1));
}

/** Whole weeks, Monday first, that cover a month. */
export function weeks(month: string): string[][] {
  const [y, m] = month.split("-").map(Number) as [number, number];
  const lead = (new Date(y, m - 1, 1).getDay() + 6) % 7;
  const days = new Date(y, m, 0).getDate();
  return Array.from({ length: Math.ceil((lead + days) / 7) }, (_, week) =>
    // Counting by calendar day, not by 24 hours, stays right when the clocks change.
    Array.from({ length: 7 }, (_, d) => dayOf(new Date(y, m - 1, 1 - lead + week * 7 + d))),
  );
}

/** The first and last moment shown for a month. */
export function span(month: string): { start: string; end: string } {
  const [y, m] = month.split("-").map(Number) as [number, number];
  return { start: new Date(y, m - 1, 1).toISOString(), end: new Date(y, m, 1).toISOString() };
}

/** Entries by day, days in order; within a day what has no time comes first. */
export function byDay(items: CalendarItem[]): [string, CalendarItem[]][] {
  const days = new Map<string, CalendarItem[]>();
  for (const item of items) {
    const day = item.on ?? dayOf(new Date(item.at!));
    days.set(day, [...(days.get(day) ?? []), item]);
  }
  for (const list of days.values())
    list.sort((a, b) => (a.at ? Date.parse(a.at) : 0) - (b.at ? Date.parse(b.at) : 0));
  return [...days].sort(([a], [b]) => a.localeCompare(b));
}

export const CALENDAR_LABELS: Record<CalendarItem["kind"], string> = {
  interview: "Interview",
  assessment: "Assessment",
  follow_up: "Follow up",
  reminder: "Reminder",
  deadline: "Last day to apply",
  offer_deadline: "Answer the offer",
  saved_deadline: "Saved job closes",
};
