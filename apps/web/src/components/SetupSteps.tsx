import Link from "next/link";

import { onboardingPath, type SetupStep, type StepKey } from "@/lib/onboarding";

import { Tick } from "./ui";

/** The setup steps: a list beside the question on desktop, a channel above it on phones. */
export function SetupSteps({
  steps,
  current,
  links = true,
  job = null,
}: {
  steps: SetupStep[];
  current: StepKey;
  links?: boolean;
  /** The job the user came from, to go back to. */
  job?: string | null;
}) {
  return (
    <ol className="setup" aria-label="Setup steps" style={{ "--n": steps.length } as object}>
      {steps.map((step, index) => {
        const isCurrent = step.key === current;
        const state = step.done ? "Done" : step.optional ? "Optional" : "To do";
        const content = (
          <>
            <Tick status={step.done ? "done" : "todo"}>{step.done ? "✓" : index + 1}</Tick>
            <span>{step.label}</span>
            <span className="setup__state">{state}</span>
          </>
        );
        return (
          <li
            key={step.key}
            data-done={step.done}
            aria-current={isCurrent ? "step" : undefined}
            style={{ "--i": index } as object}
          >
            {links ? (
              <Link href={onboardingPath(step.key, job)}>{content}</Link>
            ) : (
              <div>{content}</div>
            )}
          </li>
        );
      })}
    </ol>
  );
}
