import { STATUSES, statusLabel } from "@/lib/applications";

import { Stage } from "./ui";

const OPEN = STATUSES.filter((s) => s !== "rejected" && s !== "withdrawn");

/**
 * How far one application has come. A stage counts as reached only when the
 * history says so: skipping one never marks it as done.
 */
export function StageTrack({ status, reached }: { status: string; reached: string[] }) {
  const closed = !(OPEN as readonly string[]).includes(status);
  return (
    <div className="stack stack--tight">
      <ol className="steps" aria-label="Application stages">
        {OPEN.map((stage, index) => {
          const state = stage === status ? "current" : reached.includes(stage) ? "done" : "todo";
          return (
            <li key={stage} data-state={state} aria-current={stage === status ? "step" : undefined}>
              <span className="steps__node" aria-hidden="true">
                {state === "done" ? "✓" : index + 1}
              </span>
              <span>
                {statusLabel(stage)}
                <span className="visually-hidden">
                  {state === "done" ? " (reached)" : state === "todo" ? " (not reached)" : ""}
                </span>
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
