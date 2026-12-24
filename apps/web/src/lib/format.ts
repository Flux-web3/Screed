/** Display helpers. They only format facts the API returned; a missing value
 *  yields null so the UI omits it rather than guessing. Dates use UTC so
 *  server and browser render the same text. */
import type { JobSummary, Salary } from "./api/types";

export const WORK_MODE_LABELS: Record<string, string> = {
  remote: "Remote",
  hybrid: "Hybrid",
  on_site: "On-site",
};

export const EMPLOYMENT_TYPE_LABELS: Record<string, string> = {
  full_time: "Full-time",
  part_time: "Part-time",
  contract: "Contract",
  temporary: "Temporary",
  internship: "Internship",
  freelance: "Freelance",
};

export const SENIORITY_LABELS: Record<string, string> = {
  intern: "Intern",
  junior: "Junior",
  mid: "Mid-level",
  senior: "Senior",
  lead: "Lead",
  principal: "Principal",
  executive: "Executive",
};

export function label(
  map: Record<string, string>,
  value: string | null | undefined,
): string | null {
  if (!value) return null;
  return map[value] ?? humanize(value);
}

export function humanize(value: string): string {
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The state of a Telegram message. One that Telegram never confirmed may have arrived. */
export function deliveryLabel(status: string, reason?: string | null): string {
  return status === "failed" && reason === "delivery_unknown" ? "not confirmed" : status;
}

const PERIODS: Record<string, string> = {
  year: "year",
  month: "month",
  week: "week",
  day: "day",
  hour: "hour",
};

function amount(value: string): string {
  const number = Number(value);
  if (!Number.isFinite(number)) return value;
  return new Intl.NumberFormat("en", { maximumFractionDigits: 2 }).format(number);
}

/** "USD 50,000–70,000 / year"; null when no currency or no amount is known. */
export function salaryText(salary: Salary | null | undefined): string | null {
  if (!salary || !salary.currency || (salary.min == null && salary.max == null)) return null;
  let value: string;
  if (salary.min != null && salary.max != null && Number(salary.min) !== Number(salary.max)) {
    value = `${amount(salary.min)}–${amount(salary.max)}`;
  } else if (salary.min != null && salary.max != null) {
    value = amount(salary.min);
  } else if (salary.min != null) {
    value = `from ${amount(salary.min)}`;
  } else {
    value = `up to ${amount(salary.max as string)}`;
  }
  const period = salary.period ? PERIODS[salary.period] : undefined;
  return `${salary.currency.toUpperCase()} ${value}${period ? ` / ${period}` : ""}`;
}

export function locationText(
  job: Pick<JobSummary, "location_text" | "city" | "country_code">,
): string | null {
  if (job.location_text) return job.location_text;
  const parts = [job.city, job.country_code].filter(Boolean);
  return parts.length ? parts.join(", ") : null;
}

const DATE = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "UTC",
  timeZoneName: "short",
});

export function formatDate(value: string | null | undefined): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : DATE.format(date);
}

export function formatDateTime(value: string | null | undefined): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : DATE_TIME.format(date);
}

/** Day and month for a calendar leaf, in a time zone (the reader's own if none is given). */
export function clockIn(iso: string, timeZone?: string): string | null {
  try {
    return new Intl.DateTimeFormat("en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone,
    }).format(new Date(iso));
  } catch {
    return null; // a time zone this browser does not know
  }
}

export function dayMonth(value: string, timeZone?: string): { day: string; month: string } {
  const date = new Date(value);
  const part = (options: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat("en-GB", { ...options, timeZone }).format(date);
  return { day: part({ day: "numeric" }), month: part({ month: "short" }) };
}

/** Calendar days from `now` to `date` in the runtime's own time zone. */
function daysUntil(date: Date, now: Date): number {
  const midnight = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  return Math.round((midnight(date) - midnight(now)) / 86_400_000);
}

/** "Tomorrow, 14:30", "Fri 8 Jan, 14:30": local time, for use in the browser only. */
export function relativeDateTime(value: string, now: Date, mid = false): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const time = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" }).format(
    date,
  );
  const days = daysUntil(date, now);
  const named = { "-1": "Yesterday", 0: "Today", 1: "Tomorrow" }[days];
  const day =
    named ??
    new Intl.DateTimeFormat("en-GB", {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: date.getFullYear() === now.getFullYear() ? undefined : "numeric",
    }).format(date);
  return `${mid && named ? day.toLowerCase() : day}, ${time}`;
}

/** Whole days since a moment, in words: how long an application has sat in its stage. */
export function daysSince(value: string, now: Date): string {
  const days = Math.max(0, Math.floor((now.getTime() - new Date(value).getTime()) / 86_400_000));
  if (days === 0) return "today";
  return days === 1 ? "1 day" : `${days} days`;
}

/** "Posted 3 days ago" from the source's publication date only. */
export function freshness(publishedAt: string | null | undefined, now: Date): string | null {
  if (!publishedAt) return null;
  const published = new Date(publishedAt);
  if (Number.isNaN(published.getTime())) return null;
  const days = Math.floor((now.getTime() - published.getTime()) / 86_400_000);
  if (days < 0) return null;
  if (days === 0) return "Posted today";
  if (days === 1) return "Posted yesterday";
  return `Posted ${days} days ago`;
}

export const JOB_FUNCTION_LABELS: Record<string, string> = {
  engineering: "Engineering",
  data: "Data",
  design: "Design",
  product: "Product",
  marketing: "Marketing",
  sales: "Sales",
  customer_success: "Customer success",
  operations: "Operations",
  finance: "Finance",
  people: "People",
  legal: "Legal",
  writing: "Writing",
};

export const CATEGORY_LABELS: Record<string, string> = {
  strong: "Strong match",
  partial: "Partial match",
  weak: "Weak match",
  insufficient_information: "Not enough information",
  ineligible: "Not eligible",
};
