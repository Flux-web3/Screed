import type { PrepPlan } from "@/lib/api/types";
import { progressText } from "@/lib/prep";

import { Meter } from "./ui";

/** Checklist and question progress of one preparation plan. */
export function PlanProgress({ plan }: { plan: PrepPlan }) {
  const { tasks_done, tasks_total, answered, questions } = plan.progress;
  return (
    <div className="stack stack--tight">
      <Meter
        label={`Progress for ${plan.title}`}
        value={tasks_done}
        max={tasks_total}
        text={progressText(plan.progress)}
        hideLabel
      />
      <p className="small muted">
        {progressText(plan.progress)}, {answered} of {questions} questions answered
      </p>
    </div>
  );
}
