import type { OwnerDashboard } from "@/lib/api/types";
import { formatDate } from "@/lib/format";

export type OwnerDay = OwnerDashboard["days"][number];
export type Bar = { from: string; to: string; value: number };

export const PERIODS = [
  { days: "1", label: "Today" },
  { days: "7", label: "7 days" },
  { days: "30", label: "30 days" },
  { days: "90", label: "90 days" },
] as const;

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** The dashboard request for a page address. The API judges the dates themselves. */
export function ownerQuery(raw: Record<string, string | string[] | undefined>): URLSearchParams {
  const { from, to, days } = raw;
  if (typeof from === "string" && typeof to === "string" && DATE.test(from) && DATE.test(to))
    return new URLSearchParams({ first_day: from, last_day: to });
  const known = PERIODS.find((p) => p.days === days);
  return new URLSearchParams({ days: known?.days ?? "30" });
}

/** More days than this are drawn a week at a time, so that every bar can be seen. */
export const MOST_DAILY_BARS = 31;

/** One bar a day, or a week. Weeks end on the last day, so only the first can be short. */
export function toBars(days: OwnerDay[], key: "registered" | "clicks"): Bar[] {
  const size = days.length > MOST_DAILY_BARS ? 7 : 1;
  const bars: Bar[] = [];
  for (let end = days.length; end > 0; end -= size) {
    const part = days.slice(Math.max(0, end - size), end);
    bars.unshift({
      from: part[0]!.day,
      to: part[part.length - 1]!.day,
      value: part.reduce((sum, day) => sum + day[key], 0),
    });
  }
  return bars;
}

/** The top of the scale: a round number at or above every value. */
export function scaleTop(max: number): number {
  if (max <= 5) return Math.max(1, max);
  const unit = 10 ** Math.floor(Math.log10(max));
  return [1, 2, 5, 10].map((step) => step * unit).find((top) => top >= max)!;
}

/** "3 more than in the 7 days before". Null: there is no earlier figure to compare with. */
export function comparison(now: number, before: number | null, days: number): string {
  const earlier = days === 1 ? "by this time the day before" : `in the ${days} days before`;
  if (before === null) return "No earlier figure to compare with yet";
  if (now === before) return `The same as ${earlier}`;
  return `${Math.abs(now - before)} ${now > before ? "more" : "fewer"} than ${earlier} (${before})`;
}

export const barLabel = (bar: Bar) =>
  bar.from === bar.to ? formatDate(bar.from) : `${formatDate(bar.from)} to ${formatDate(bar.to)}`;
