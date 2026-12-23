/** Shared labels and helpers for the application workspace. */
export const STATUSES = [
  "interested",
  "preparing",
  "applied",
  "assessment",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
] as const;
/** Before anything was sent to the employer: such an application has no date. */
export const UNSENT_STATUSES = ["interested", "preparing"] as const;
/** The stages of an application that was sent; Rejected and Withdrawn close it. */
export const SENT_STATUSES = ["applied", "assessment", "interview", "offer"] as const;
export const OPEN_STATUSES = [...UNSENT_STATUSES, ...SENT_STATUSES] as const;
export type ApplicationStatus = (typeof STATUSES)[number];

export const STATUS_LABELS: Record<ApplicationStatus, string> = {
  interested: "Interested",
  preparing: "Preparing",
  applied: "Applied",
  assessment: "Assessment",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
};

export function isUnsent(status: string): boolean {
  return (UNSENT_STATUSES as readonly string[]).includes(status);
}

export function isClosed(status: string): boolean {
  return status === "rejected" || status === "withdrawn";
}

/** How the candidate says they applied. SCREED never submits or verifies it. */
export const SUBMISSION_CHANNELS: Record<string, string> = {
  company_site: "Company website",
  job_board: "Job board",
  email: "Email",
  recruiter: "Recruiter",
  referral: "Referral",
  in_person: "In person",
  other: "Other",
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
  materials_updated: "Resume and materials updated",
  archived: "Archived",
  restored: "Restored from the archive",
};

const FOLLOW_UP_CHANNEL_LABELS: Record<string, string> = {
  email: "by email",
  phone: "by phone",
  message: "by message",
  in_person: "in person",
};

/** What happened, in words: a follow-up that was sent is not one that was cleared. */
export function eventLabel(event: { kind: string; details?: unknown }): string {
  const details = (event.details ?? {}) as { outcome?: unknown; channel?: unknown };
  if (event.kind === "follow_up_cleared" && details.outcome === "sent") {
    const how = FOLLOW_UP_CHANNEL_LABELS[String(details.channel)];
    return how ? `Followed up ${how}` : "Followed up";
  }
  if (event.kind === "follow_up_cleared" && details.outcome === "dismissed") {
    return "Follow-up not needed";
  }
  return EVENT_LABELS[event.kind] ?? event.kind;
}

export const JOB_STATE_LABELS: Record<string, string> = {
  active: "Listing active",
  expired: "Listing expired",
  removed: "Listing removed",
  merged: "Listing merged into another",
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status as ApplicationStatus] ?? status;
}

/** A chosen day → a moment on it. Midday keeps it on that day in nearby time
 *  zones; today, or no day, means "now" and is left to the API. */
export function dayToIso(day: string | null | undefined, now = new Date()): string | undefined {
  if (!day || day === isoToLocalInput(now.toISOString()).slice(0, 10)) return undefined;
  return localInputToIso(`${day}T12:00`) ?? undefined;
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
