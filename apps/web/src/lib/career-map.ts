/**
 * The career map: six real areas of a job search, each with a stated yes or no
 * test on the user's own records. It is a map of what is in place, not a score.
 */
import type { ApplicationOverview, CareerDocument, PrepOverview } from "./api/types";
import type { Completeness } from "./profile";

export type CareerArea = {
  key: "profile" | "targets" | "skills" | "documents" | "applications" | "prep";
  label: string;
  href: string;
  done: boolean;
  /** What is there, or what would put it in place. */
  detail: string;
};

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const UNKNOWN = "Could not be loaded";

export function careerMap({
  completeness,
  documents,
  applications,
  prep,
}: {
  completeness: Completeness | null;
  documents: CareerDocument[] | null;
  applications: ApplicationOverview | null;
  prep: PrepOverview | null;
}): CareerArea[] {
  const section = (key: string) => completeness?.sections.find((s) => s.key === key);
  /** In place when every listed section is; otherwise says what the first gap needs. */
  const fromProfile = (
    key: CareerArea["key"],
    label: string,
    href: string,
    keys: string[],
    ready: string,
  ): CareerArea => {
    const gap = keys.map(section).find((s) => !s?.done);
    const done = Boolean(completeness) && !gap;
    return {
      key,
      label,
      href: gap?.action ?? href,
      done,
      detail: !completeness ? UNKNOWN : done ? ready : (gap?.detail ?? UNKNOWN),
    };
  };
  const docs = documents?.filter((d) => d.status !== "archived").length ?? 0;
  const tracked = applications ? applications.total + applications.archived : 0;
  const plan = prep?.plans.find((p) => p.progress.tasks_done > 0);
  const answers = prep?.answers ?? 0;
  return [
    fromProfile(
      "profile",
      "Profile",
      "/profile",
      ["intro", "experience", "education"],
      "Introduction, experience and education",
    ),
    fromProfile("skills", "Skills", "/profile/skills", ["skills"], section("skills")?.detail ?? ""),
    fromProfile(
      "targets",
      "Job targets",
      "/profile/preferences",
      ["targets", "where"],
      "Roles and places are set",
    ),
    {
      key: "documents",
      label: "Documents",
      href: "/documents",
      done: docs > 0,
      detail: !documents
        ? UNKNOWN
        : docs
          ? plural(docs, "resume or letter", "resumes and letters")
          : "Create a resume or cover letter",
    },
    {
      key: "applications",
      label: "Applications",
      href: "/applications",
      done: tracked > 0,
      detail: !applications
        ? UNKNOWN
        : tracked
          ? `${tracked} tracked`
          : "Track your first application",
    },
    {
      key: "prep",
      label: "Interview prep",
      href: plan ? `/prep/${plan.id}` : "/prep",
      done: Boolean(plan) || answers > 0,
      detail: !prep
        ? UNKNOWN
        : plan
          ? `${plan.progress.tasks_done} of ${plan.progress.tasks_total} tasks done`
          : answers
            ? plural(answers, "answer") + " written"
            : "Start a plan or write an answer",
    },
  ];
}
