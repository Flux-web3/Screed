import { OPEN_STATUSES, isClosed, isUnsent, statusLabel } from "@/lib/applications";

import { Stage } from "./ui";

/**
 * How far one application has come. A stage counts as reached only when the
 * history says so: skipping one never marks it as done. The stages before
 * applying are left out when the application never was in them.
 */
export function StageTrack({ status, reached }: { status: string; reached: string[] }) {
  const stages = OPEN_STATUSES.filter(
    (stage) => !isUnsent(stage) || isUnsent(status) || reached.includes(stage),
  );
  return (
    <div className="stack stack--tight">
      <ol
        className="stage-track"
        aria-label="Application stages"
        data-long={stages.length > 4 || undefined}
      >
        {stages.map((stage) => {
          const state = stage === status ? "current" : reached.includes(stage) ? "done" : "todo";
          return (
            <li
              key={stage}
              data-stage={stage}
              data-state={state}
              aria-current={stage === status ? "step" : undefined}
            >
              {statusLabel(stage)}
              <span className="visually-hidden">
                {state === "done" ? " (reached)" : state === "todo" ? " (not reached)" : ""}
              </span>
            </li>
          );
        })}
      </ol>
      {isClosed(status) ? (
        <p className="small">
          This application is closed: <Stage status={status} />
        </p>
      ) : null}
    </div>
  );
}
