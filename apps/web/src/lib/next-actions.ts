/** What to do next, worked out from the user's own records. Nothing is invented:
 *  with nothing outstanding the list is empty. */
import type {
  ApplicationOverview,
  MatchSummary,
  MatchingState,
  PrepOverview,
  ProfileOverview,
} from "./api/types";
import { formatDate, formatDateTime } from "./format";
import type { Completeness } from "./profile";

export type NextAction = { key: string; title: string; detail: string; cta: string; href: string };

const SOON = 7 * 86_400_000;

export function nextActions({
  applications,
  prep,
  profile,
  matching,
  hasPreferences,
  topMatch,
  now,
}: {
  applications: ApplicationOverview | null;
  prep: PrepOverview | null;
  profile: ProfileOverview | null;
  matching: MatchingState | null;
  hasPreferences: boolean;
  topMatch: MatchSummary | null;
  now: Date;
}): NextAction[] {
  const actions: NextAction[] = [];
  for (const interview of applications?.upcoming_interviews ?? []) {
    const wait = new Date(interview.scheduled_at).getTime() - now.getTime();
    if (wait < 0 || wait > SOON) continue;
    const plan = prep?.plans.find((p) => p.application_id === interview.application_id);
    const left = plan ? plan.progress.tasks_total - plan.progress.tasks_done : null;
    if (left === 0) continue;
    actions.push({
      key: `interview-${interview.id}`,
      title: `Prepare for your interview at ${interview.company_name}`,
      detail: `${formatDateTime(interview.scheduled_at)}. ${
        left === null
          ? "You have no preparation plan for it yet."
          : `${left} preparation task${left === 1 ? "" : "s"} left.`
      }`,
      cta: plan ? "Continue preparing" : "Open application",
      href: plan ? `/prep/${plan.id}` : `/applications/${interview.application_id}`,
    });
  }
  for (const app of applications?.overdue_follow_ups ?? []) {
    actions.push({
      key: `follow-up-${app.id}`,
      title: `Follow up with ${app.company_name}`,
      detail: `${app.job_title}. This was due ${formatDate(app.next_follow_up_at)}.`,
      cta: "Open application",
      href: `/applications/${app.id}`,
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
