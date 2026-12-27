/**
 * Setup steps, derived from what the account has actually saved. There is no
 * separate "onboarding state": leaving and coming back always resumes correctly.
 */
import type { CompletenessSection } from "./profile";

export type StepKey =
  "connect" | "basics" | "resume" | "background" | "skills" | "targets" | "alerts";

export type SetupStep = {
  key: StepKey;
  label: string;
  title: string;
  why: string;
  optional: boolean;
  done: boolean;
};

export type SetupFacts = {
  sections: Pick<CompletenessSection, "key" | "done">[];
  resumes: number;
  alertsOn: boolean;
};

export function setupSteps({ sections, resumes, alertsOn }: SetupFacts): SetupStep[] {
  const done = (key: string) => sections.some((s) => s.key === key && s.done);
  return [
    {
      key: "connect",
      label: "Telegram",
      title: "Telegram is connected",
      why: "Your Telegram account is your SCREED account, and the only place alerts are sent.",
      optional: false,
      done: true, // The page is only reachable once Telegram is linked.
    },
    {
      key: "basics",
      label: "About you",
      title: "Introduce yourself",
      why: "Your headline and summary open every resume and cover letter SCREED helps you draft.",
      optional: false,
      done: done("intro"),
    },
    {
      key: "resume",
      label: "Resume",
      title: "Import a resume",
      why: "The quickest way to fill in the next two steps. You review every item before it is added.",
      optional: true,
      done: resumes > 0,
    },
    {
      key: "background",
      label: "Background",
      title: "Add your experience and education",
      why: "Roles with dates let SCREED check each job's requirements against what you have done.",
      optional: false,
      done: done("experience") && done("education"),
    },
    {
      key: "skills",
      label: "Skills",
      title: "Confirm your skills",
      why: "Job pages compare a listing's skills with yours. Three confirmed skills complete this step.",
      optional: false,
      done: done("skills"),
    },
    {
      key: "targets",
      label: "Job targets",
      title: "Say what you are looking for",
      why: "Matches are ranked only against what you enter here: roles, places and how you want to work.",
      optional: false,
      done: done("targets") && done("where"),
    },
    {
      key: "alerts",
      label: "Alerts",
      title: "Choose your alerts",
      why: "SCREED sends nothing until you turn alerts on. You choose how often, and the minimum score.",
      optional: true,
      done: alertsOn,
    },
  ];
}

/** Required steps only: optional ones never hold anyone back. */
export function setupProgress(steps: SetupStep[]) {
  const required = steps.filter((s) => !s.optional);
  const done = required.filter((s) => s.done).length;
  return { done, total: required.length, complete: done === required.length };
}

/** The steps left before the profile can be used to apply, or null when it is ready. */
export function setupLeft(sections: SetupFacts["sections"]) {
  const { done, total, complete } = setupProgress(
    setupSteps({ sections, resumes: 0, alertsOn: false }),
  );
  return complete ? null : { done, total };
}

/** The requested step, or the first unfinished required one. */
export function currentStep(steps: SetupStep[], requested?: string): SetupStep {
  return (
    steps.find((s) => s.key === requested) ??
    steps.find((s) => !s.optional && !s.done) ??
    steps[steps.length - 1]!
  );
}

export function neighbours(steps: SetupStep[], key: StepKey) {
  const index = steps.findIndex((s) => s.key === key);
  return { previous: steps[index - 1] ?? null, next: steps[index + 1] ?? null };
}

/** A step's address. It keeps the job the user came from, to go back to. */
export function onboardingPath(step: StepKey, job: string | null = null): string {
  return `/onboarding?step=${step}${job ? `&job=${job}` : ""}`;
}
