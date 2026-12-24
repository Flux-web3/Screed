/** What to do next, worked out from the user's own records. Nothing is invented:
 *  with nothing outstanding the list is empty. */
import type {
  ApplicationOverview,
  MatchSummary,
  MatchingState,
  PrepOverview,
  ProfileOverview,
} from "./api/types";
import { isUnsent } from "./applications";
import { formatDate } from "./format";
import type { Completeness } from "./profile";

export type NextAction = {
  key: string;
  title: string;
  detail: string;
  /** A moment the detail starts with, shown in the reader's own time zone. */
  at?: string;
  overdue?: boolean;
  cta: string;
  href: string;
};

export type AgendaItem = {
  key: string;
  kind: "interview" | "follow_up" | "suggested" | "deadline" | "offer";
  at: string;
  /** Only the day is known: `at` is then its end, and is not shown as a time. */
  on?: string;
  overdue: boolean;
  applicationId: string;
  company: string;
  role: string;
  interviewKind?: string;
  /** The application is not sent yet, so what is due is applying. */
  unsent?: boolean;
};

/** Interviews, follow-ups (planned and suggested), and last days to apply or answer, by date. */
export function agenda(overview: ApplicationOverview, now: Date): AgendaItem[] {
  const items: AgendaItem[] = overview.upcoming_interviews.map((i) => ({
    key: `interview-${i.id}`,
    kind: "interview",
    at: i.scheduled_at,
    overdue: false,
    applicationId: i.application_id,
    company: i.company_name,
    role: i.job_title,
    interviewKind: i.kind,
  }));
  for (const app of [...overview.overdue_follow_ups, ...overview.follow_ups_due_soon]) {
    if (!app.next_follow_up_at) continue;
    items.push({
      key: `follow-up-${app.id}`,
      kind: "follow_up",
      at: app.next_follow_up_at,
      overdue: new Date(app.next_follow_up_at) < now,
      applicationId: app.id,
      company: app.company_name,
      role: app.job_title,
      unsent: isUnsent(app.status),
    });
  }
  for (const app of overview.deadlines) {
    if (!app.deadline_on) continue;
    const at = `${app.deadline_on}T23:59:59Z`;
    items.push({
      key: `deadline-${app.id}`,
      kind: "deadline",
      at,
      on: app.deadline_on,
      overdue: new Date(at) < now,
      applicationId: app.id,
      company: app.company_name,
      role: app.job_title,
    });
  }
  for (const suggestion of overview.suggested_follow_ups) {
    items.push({
      key: `suggested-${suggestion.application_id}`,
      kind: "suggested",
      at: `${suggestion.on}T23:59:59Z`,
      on: suggestion.on,
      overdue: false,
      applicationId: suggestion.application_id,
      company: suggestion.company_name,
      role: suggestion.job_title,
    });
  }
  for (const offer of overview.offers_to_answer) {
    if (!offer.respond_by) continue;
    const at = `${offer.respond_by}T23:59:59Z`;
    items.push({
      key: `offer-${offer.application_id}`,
      kind: "offer",
      at,
      on: offer.respond_by,
      overdue: new Date(at) < now,
      applicationId: offer.application_id,
      company: offer.company_name,
      role: offer.job_title,
    });
  }
  return items.sort((a, b) => new Date(a.at).getTime() - new Date(b.at).getTime());
}

const SOON = 7 * 86_400_000;

export function nextActions({
  applications,
  prep,
  profile,
  matching,
  hasPreferences,
  topMatch,
  captures = 0,
  now,
}: {
  applications: ApplicationOverview | null;
  prep: PrepOverview | null;
  profile: ProfileOverview | null;
  matching: MatchingState | null;
  hasPreferences: boolean;
  topMatch: MatchSummary | null;
  /** Vacancies read from elsewhere and not confirmed yet. */
  captures?: number;
  now: Date;
}): NextAction[] {
  const actions: NextAction[] = [];
  for (const offer of applications?.offers_to_answer ?? []) {
    actions.push({
      key: `offer-${offer.application_id}`,
      title: `Answer the offer from ${offer.company_name}`,
      detail: offer.respond_by
        ? `${offer.job_title}. They expect an answer by ${formatDate(offer.respond_by)}.`
        : `${offer.job_title}. No date is recorded for your answer.`,
      cta: "Open offer",
      href: `/applications/${offer.application_id}`,
    });
  }
  for (const interview of applications?.upcoming_interviews ?? []) {
    const wait = new Date(interview.scheduled_at).getTime() - now.getTime();
    if (wait < 0 || wait > SOON) continue;
    const plan = prep?.plans.find((p) => p.application_id === interview.application_id);
    const left = plan ? plan.progress.tasks_total - plan.progress.tasks_done : null;
    if (left === 0) continue;
    actions.push({
      key: `interview-${interview.id}`,
      title: `Prepare for your ${interview.kind === "assessment" ? "assessment" : "interview"} at ${interview.company_name}`,
      at: interview.scheduled_at,
      detail:
        left === null
          ? "You have no preparation plan for it yet."
          : `${left} preparation task${left === 1 ? "" : "s"} left.`,
      cta: plan ? "Continue preparing" : "Open application",
      href: plan ? `/prep/${plan.id}` : `/applications/${interview.application_id}`,
    });
  }
  for (const app of applications?.overdue_follow_ups ?? []) {
    actions.push({
      key: `follow-up-${app.id}`,
      title: isUnsent(app.status)
        ? `Finish applying to ${app.company_name}`
        : `Follow up with ${app.company_name}`,
      at: app.next_follow_up_at ?? undefined,
      overdue: true,
      detail: `${app.job_title}.`,
      cta: "Open application",
      href: `/applications/${app.id}`,
    });
  }
  for (const app of applications?.deadlines ?? []) {
    const left = new Date(`${app.deadline_on}T23:59:59Z`).getTime() - now.getTime();
    if (left < 0 || left > 3 * 86_400_000) continue;
    actions.push({
      key: `deadline-${app.id}`,
      title: `Apply to ${app.company_name} by ${formatDate(app.deadline_on)}`,
      detail: `${app.job_title}. You have not recorded that you applied.`,
      cta: "Open application",
      href: `/applications/${app.id}`,
    });
  }
  const lost = applications?.undelivered_reminders ?? [];
  if (lost[0]) {
    actions.push({
      key: "undelivered",
      title: `${lost.length === 1 ? "A reminder" : `${lost.length} reminders`} may not have reached you`,
      detail: `Telegram did not confirm ${lost.length === 1 ? "it" : "them"}. Check the connection, then send again.`,
      cta: "See the reminder",
      href: `/applications/${lost[0].application_id}`,
    });
  }
  for (const suggestion of applications?.suggested_follow_ups ?? []) {
    if (!suggestion.due) continue;
    actions.push({
      key: `suggested-${suggestion.application_id}`,
      title: `Consider writing to ${suggestion.company_name}`,
      detail: suggestion.reason,
      cta: "See why",
      href: `/applications/${suggestion.application_id}#follow-up`,
    });
  }
  for (const interview of applications?.interviews_to_review ?? []) {
    actions.push({
      key: `review-${interview.id}`,
      title: `Note how it went at ${interview.company_name}`,
      detail: "What went well and what they asked helps you in the next round.",
      cta: "Review it",
      href: `/applications/${interview.application_id}`,
    });
  }
  if (captures > 0) {
    actions.push({
      key: "captures",
      title: `Check ${captures === 1 ? "the vacancy" : `${captures} vacancies`} you added`,
      detail: "Nothing is saved to your applications until you confirm the details.",
      cta: "Check the details",
      href: "/applications/new",
    });
  }
  if (!hasPreferences) {
    actions.push({
      key: "targets",
      title: "Say what you are looking for",
      detail: "SCREED ranks open jobs once it knows your target roles.",
      cta: "Set job targets",
      href: "/onboarding?step=targets",
    });
  }
  if (profile && profile.resumes_pending_review > 0) {
    const n = profile.resumes_pending_review;
    actions.push({
      key: "resume",
      title: `Review ${n === 1 ? "your imported resume" : `${n} imported resumes`}`,
      detail: "Nothing is added to your profile until you accept it.",
      cta: "Review",
      href: "/profile/resume",
    });
  }
  if (matching && (matching.status === "stale" || matching.status === "never_calculated")) {
    actions.push({
      key: "matches",
      title: matching.status === "stale" ? "Update your matches" : "Calculate your matches",
      detail:
        matching.status === "stale"
          ? "Your preferences or the listings changed since they were last ranked."
          : "Rank open jobs against your preferences.",
      cta: "Open matches",
      href: "/matches",
    });
  }
  if (topMatch) {
    actions.push({
      key: "top-match",
      title: `Look at ${topMatch.job.title}`,
      detail: `Your highest-ranked match, at ${topMatch.score} out of 100${
        topMatch.job.company ? `, with ${topMatch.job.company.name}` : ""
      }.`,
      cta: "View job",
      href: `/jobs/${topMatch.job.id}`,
    });
  }
  const gap = (profile?.completeness as unknown as Completeness | undefined)?.improvements[0];
  if (gap) {
    actions.push({
      key: "profile",
      title: `Complete your profile: ${gap.label.toLowerCase()}`,
      detail: gap.detail,
      cta: "Update profile",
      href: gap.action,
    });
  }
  return actions;
}
