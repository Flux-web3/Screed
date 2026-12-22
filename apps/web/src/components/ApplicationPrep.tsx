import Link from "next/link";

import { PrepStartButton } from "@/components/PrepStartButton";
import type { ApplicationDetail, PrepPlan } from "@/lib/api/types";
import { progressShare, progressText } from "@/lib/prep";

/** Preparation for this application: plans, progress and the next interview. */
export function ApplicationPrep({ app, plans }: { app: ApplicationDetail; plans: PrepPlan[] }) {
  // The API already works out the next upcoming interview; match it by time.
  const nextAt = app.next_interview_at ? new Date(app.next_interview_at).getTime() : null;
  const next = app.interviews.find(
    (i) => i.status === "scheduled" && new Date(i.scheduled_at).getTime() === nextAt,
  );
  const active = plans.filter((p) => p.status === "active");
  return (
    <section className="card stack" aria-labelledby="prep-title" style={{ gap: 8 }}>
      <h2 id="prep-title" style={{ fontSize: "1rem", margin: 0 }}>
        Interview preparation
      </h2>
      {next && (
        <p className="small" style={{ margin: 0 }}>
          Next interview: {new Date(next.scheduled_at).toLocaleString()} ({next.kind})
        </p>
      )}
      {active.length === 0 ? (
        <>
          <p className="small muted" style={{ margin: 0 }}>
            No preparation plan yet. A plan gives you a checklist, questions based on this role and
            your profile, and practice.
          </p>
          <PrepStartButton target={next ? { interview_id: next.id } : { application_id: app.id }} />
        </>
      ) : (
        <ul
          className="stack"
          style={{ gap: 6, listStyle: "none", padding: 0 }}
          aria-label="Preparation plans"
        >
          {active.map((p) => (
            <li key={p.id}>
              <Link href={`/prep/${p.id}`}>{p.title}</Link>
              <progress
                max={1}
                value={progressShare(p.progress)}
                aria-label={`Progress for ${p.title}`}
                style={{ display: "block", width: "100%" }}
              />
              <span className="small">
                {progressText(p.progress)}
                {p.progress.tasks_total - p.progress.tasks_done > 0
                  ? ` · ${p.progress.tasks_total - p.progress.tasks_done} outstanding`
                  : ""}
                {` · ${p.progress.answered}/${p.progress.questions} questions answered`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
