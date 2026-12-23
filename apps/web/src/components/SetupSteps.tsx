import Link from "next/link";

import type { SetupStep, StepKey } from "@/lib/onboarding";

/** The setup steps as a track: done, current, still to come. */
export function SetupSteps({
  steps,
  current,
  links = true,
}: {
  steps: SetupStep[];
  current: StepKey;
  links?: boolean;
}) {
  return (
    <ol className="steps steps--compact" aria-label="Setup steps">
      {steps.map((step, index) => {
        const isCurrent = step.key === current;
        const content = (
          <>
            <span className="steps__node" aria-hidden="true">
              {step.done ? "✓" : index + 1}
            </span>
            <span>
              {step.label}
              <span className="visually-hidden">
                {step.done ? " (done)" : step.optional ? " (optional)" : " (to do)"}
              </span>
            </span>
          </>
        );
        return (
          <li
            key={step.key}
            data-state={isCurrent ? "current" : step.done ? "done" : "todo"}
            aria-current={isCurrent ? "step" : undefined}
          >
            {links ? <Link href={`/onboarding?step=${step.key}`}>{content}</Link> : content}
          </li>
        );
      })}
    </ol>
  );
}
