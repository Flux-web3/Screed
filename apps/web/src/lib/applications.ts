/** Shared labels and helpers for the application workspace. */
export const STATUSES = [
  "started",
  "applied",
  "screening",
  "assessment",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
] as const;
/** The stages of an application that was sent. "started" comes before, two others close it. */
export const OPEN_STATUSES = ["applied", "screening", "assessment", "interview", "offer"] as const;
export type ApplicationStatus = (typeof STATUSES)[number];

export const STATUS_LABELS: Record<ApplicationStatus, string> = {
  started: "To apply",
  applied: "Applied",
  screening: "Screening",
  assessment: "Assessment",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
};

export const INTERVIEW_KINDS = [
  "phone",
  "video",
  "onsite",
  "technical",
  "assessment",
  "other",
] as const;
export const INTERVIEW_KIND_LABELS: Record<string, string> = {
  phone: "Phone",
  video: "Video",
  onsite: "On-site",
  technical: "Technical",
  assessment: "Assessment",
  other: "Other",
};

export const EVENT_LABELS: Record<string, string> = {
  created: "Application tracked",
  status_changed: "Status changed",
  details_updated: "Details updated",
  note_updated: "Notes updated",
  follow_up_set: "Follow-up scheduled",
  follow_up_cleared: "Follow-up cleared",
  interview_scheduled: "Interview scheduled",
  interview_updated: "Interview updated",
  interview_completed: "Interview completed",
  interview_cancelled: "Interview cancelled",
  reminder_added: "Reminder added",
  reminder_cancelled: "Reminder cancelled",
  materials_updated: "Documents chosen",
  archived: "Archived",
  unarchived: "Taken out of the archive",
  contact_added: "Contact added",
  contact_updated: "Contact changed",
  contact_removed: "Contact removed",
  offer_updated: "Offer updated",
  offer_removed: "Offer removed",
};

export const DECISION_LABELS = {
  open: "Not answered yet",
  negotiating: "Negotiating",
  accepted: "Accepted",
  declined: "Declined",
  lapsed: "Lapsed or withdrawn",
} as const;
export const PERIOD_LABELS = {
  hour: "hour",
  day: "day",
  week: "week",
  month: "month",
  year: "year",
} as const;

/** "NGN 450,000 a month", as the user entered it. */
export function offerText(offer: {
  amount: number | null;
  currency: string | null;
  pay_period: string | null;
}): string | null {
  if (offer.amount === null || !offer.currency || !offer.pay_period) return null;
  const amount = new Intl.NumberFormat("en", { maximumFractionDigits: 2 }).format(offer.amount);
  return `${offer.currency} ${amount} ${offer.pay_period === "hour" ? "an" : "a"} ${offer.pay_period}`;
}

export const JOB_STATE_LABELS: Record<string, string> = {
  active: "Listing active",
  aged_out: "Listing no longer active",
  undated: "Listing no longer active",
  expired: "Listing expired",
  removed: "Listing removed",
  merged: "Listing merged into another",
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status as ApplicationStatus] ?? status;
}

/** `datetime-local` input value (local wall time) → ISO string with offset. */
export function localInputToIso(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** ISO string → `datetime-local` input value in the browser's time zone. */
export function isoToLocalInput(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** A rate the API may withhold on small samples; never shows a misleading %. */
export function rateText(rate: { value: number | null; reason: string | null }): string {
  if (rate.value === null) return `Not enough data (${rate.reason ?? "too few applications"})`;
  return `${(rate.value * 100).toFixed(1)}%`;
}

const WEEK_MS = 7 * 86_400_000;

const CLOSED_STATUSES: readonly string[] = ["rejected", "withdrawn"];

/** Planned follow-ups of applications that are not closed, "To apply" included, as in the bot, in the order given: overdue, this week, later. */
export function followUps<T extends { status: string; next_follow_up_at: string | null }>(
  applications: T[],
  now: Date,
): { title: string; overdue: boolean; items: T[] }[] {
  const planned = applications.filter(
    (a) => a.next_follow_up_at && !CLOSED_STATUSES.includes(a.status),
  );
  const wait = (a: T) => new Date(a.next_follow_up_at!).getTime() - now.getTime();
  return [
    { title: "Overdue", overdue: true, items: planned.filter((a) => wait(a) < 0) },
    {
      title: "Next 7 days",
      overdue: false,
      items: planned.filter((a) => wait(a) >= 0 && wait(a) < WEEK_MS),
    },
    { title: "Later", overdue: false, items: planned.filter((a) => wait(a) >= WEEK_MS) },
  ].filter((group) => group.items.length);
}
