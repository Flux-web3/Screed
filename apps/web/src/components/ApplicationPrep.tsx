import Link from "next/link";

import { PlanProgress } from "@/components/PlanProgress";
import { PrepStartButton } from "@/components/PrepStartButton";
import type { ApplicationDetail, PrepPlan } from "@/lib/api/types";
import { INTERVIEW_KIND_LABELS } from "@/lib/applications";
import { formatDateTime } from "@/lib/format";

/** Preparation for this application: plans, progress and the next interview. */
export function ApplicationPrep({ app, plans }: { app: ApplicationDetail; plans: PrepPlan[] }) {
  // The API already works out the next upcoming interview; match it by time.
  const nextAt = app.next_interview_at ? new Date(app.next_interview_at).getTime() : null;
  const next = app.interviews.find(
    (i) => i.status === "scheduled" && new Date(i.scheduled_at).getTime() === nextAt,
  );
  const active = plans.filter((p) => p.status === "active");
  return (
    <section className="panel" aria-labelledby="prep-title">
      <h2 id="prep-title">Interview preparation</h2>
      {next && (
        <p className="small">
          Next interview: {formatDateTime(next.scheduled_at)} (
          {INTERVIEW_KIND_LABELS[next.kind] ?? next.kind})
        </p>
      )}
      {active.length === 0 ? (
        <>
          <p className="small muted">
            No preparation plan yet. A plan gives you a checklist, questions based on this role and
            your profile, and practice.
          </p>
          <PrepStartButton target={next ? { interview_id: next.id } : { application_id: app.id }} />
        </>
      ) : (
        <ul className="rows" aria-label="Preparation plans">
          {active.map((p) => (
            <li key={p.id} className="stack stack--tight">
              <Link className="item__title" href={`/prep/${p.id}`}>
                {p.title}
              </Link>
              <PlanProgress plan={p} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
