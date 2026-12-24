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

/** What the user can record themselves, in the order it usually happens. */
export const ACTIVITY_LABELS: Record<string, string> = {
  email: "Email",
  message: "Message",
  call: "Phone call",
  meeting: "Meeting",
  assessment_received: "Assessment received",
  assessment_started: "Assessment started",
  assessment_completed: "Assessment completed",
  offer_received: "Offer received",
  offer_negotiated: "Offer negotiated",
  offer_accepted: "Offer accepted",
  offer_declined: "Offer declined",
  note: "Note",
};
/** Written by one side or the other. */
export const TWO_WAY = ["email", "message", "call"];

/** The stage an activity usually means. Only offered; the user decides. */
export const ACTIVITY_STATUS: Record<string, ApplicationStatus> = {
  assessment_received: "assessment",
  offer_received: "offer",
  offer_declined: "withdrawn",
};

export const CONTACT_ROLE_LABELS: Record<string, string> = {
  recruiter: "Recruiter",
  hiring_manager: "Hiring manager",
  interviewer: "Interviewer",
  referrer: "Referrer",
  other: "Other",
};

export const EVENT_LABELS: Record<string, string> = {
  created: "Added to your applications",
  status_changed: "Status changed",
  details_updated: "Details updated",
  note_updated: "Notes updated",
  follow_up_set: "Follow-up scheduled",
  follow_up_cleared: "Follow-up cleared",
  interview_scheduled: "Interview scheduled",
  interview_updated: "Interview updated",
  interview_completed: "Interview completed",
  interview_cancelled: "Interview cancelled",
  assessment_scheduled: "Assessment scheduled",
  assessment_updated: "Assessment updated",
  assessment_cancelled: "Assessment cancelled",
  reminder_added: "Reminder added",
  reminder_cancelled: "Reminder cancelled",
  materials_updated: "Resume and materials updated",
  contact_added: "Contact added",
  contact_updated: "Contact updated",
  contact_removed: "Contact deleted",
  vacancy_updated: "Vacancy details updated",
  archived: "Archived",
  restored: "Restored from the archive",
  ...ACTIVITY_LABELS,
};

/** Kinds of history, for filtering the timeline. */
export const EVENT_GROUPS: Record<string, { label: string; kinds: string[] }> = {
  stages: { label: "Stages", kinds: ["created", "status_changed"] },
  contact: { label: "Contact with employers", kinds: ["email", "message", "call", "meeting"] },
  interviews: {
    label: "Interviews and assessments",
    kinds: [
      "interview_scheduled",
      "interview_updated",
      "interview_completed",
      "interview_cancelled",
      "assessment_scheduled",
      "assessment_updated",
      "assessment_cancelled",
      "assessment_received",
      "assessment_started",
      "assessment_completed",
    ],
  },
  offers: {
    label: "Offers",
    kinds: ["offer_received", "offer_negotiated", "offer_accepted", "offer_declined"],
  },
  follow_ups: {
    label: "Follow-ups and reminders",
    kinds: ["follow_up_set", "follow_up_cleared", "reminder_added", "reminder_cancelled"],
  },
  notes: { label: "Notes", kinds: ["note", "note_updated"] },
};

const FOLLOW_UP_CHANNEL_LABELS: Record<string, string> = {
  email: "by email",
  phone: "by phone",
  message: "by message",
  in_person: "in person",
};

/** What happened, in words: a follow-up that was sent is not one that was cleared. */
export function eventLabel(event: { kind: string; details?: unknown }): string {
  const details = (event.details ?? {}) as Record<string, unknown>;
  if (TWO_WAY.includes(event.kind) && details.direction) {
    const received = details.direction === "received";
    if (event.kind === "call") return received ? "They called you" : "You called them";
    return `${ACTIVITY_LABELS[event.kind]} ${received ? "received" : "sent"}`;
  }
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

// --- a vacancy from elsewhere -----------------------------------------------------------

export const WORK_MODE_LABELS: Record<string, string> = {
  remote: "Remote",
  hybrid: "Hybrid",
  on_site: "On-site",
};
export const EMPLOYMENT_LABELS: Record<string, string> = {
  full_time: "Full time",
  part_time: "Part time",
  contract: "Contract",
  temporary: "Temporary",
  internship: "Internship",
  freelance: "Freelance",
};
export const PERIOD_LABELS: Record<string, string> = {
  hour: "per hour",
  day: "per day",
  week: "per week",
  month: "per month",
  year: "per year",
};

export type Proposal = { value: unknown; confidence: number; rule: string; excerpt?: string };

/** How sure the reading is, in words: the number means nothing to a reader. */
export function certainty(confidence: number): { label: string; sure: boolean } {
  if (confidence >= 0.85) return { label: "Read from the text", sure: true };
  if (confidence >= 0.6) return { label: "Probably right, please check", sure: true };
  return { label: "A guess, please check", sure: false };
}

export type Origin = {
  origin: "extracted" | "user" | "given";
  confidence?: number;
  excerpt?: string;
  replaced?: unknown;
  cleared?: boolean;
};

/** Where a saved value comes from, in words. */
export function originLabel(origin: Origin | undefined): string {
  if (!origin) return "";
  if (origin.origin === "extracted") return "read from the text, confirmed by you";
  if (origin.origin === "given") return "the link you gave";
  if (origin.replaced !== undefined) return "changed by you";
  return "entered by you";
}

/** One item per line, as typed into a text area. */
export function lines(value: string | null | undefined): string[] {
  return (value ?? "")
    .split("\n")
    .map((line) => line.replace(/^[\s•*–-]+/, "").trim())
    .filter(Boolean);
}
