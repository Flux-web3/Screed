import { OPEN_STATUSES, statusLabel } from "@/lib/applications";

import { Stage } from "./ui";

/**
 * How far one application has come. A stage counts as reached only when the
 * history says so: skipping one never marks it as done.
 */
export function StageTrack({ status, reached }: { status: string; reached: string[] }) {
  const closed = !(OPEN_STATUSES as readonly string[]).includes(status);
  return (
    <div className="stack stack--tight">
      <ol className="stage-track" aria-label="Application stages">
        {OPEN_STATUSES.map((stage) => {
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
      {closed ? (
        <p className="small">
          This application is closed: <Stage status={status} />
        </p>
      ) : null}
    </div>
  );
}
