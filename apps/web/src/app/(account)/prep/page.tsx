import Link from "next/link";

import { PlanProgress } from "@/components/PlanProgress";
import { PrepStartButton } from "@/components/PrepStartButton";
import { EmptyState } from "@/components/States";
import { Meter, PageHead, Panel } from "@/components/ui";
import { DateLeaf, When } from "@/components/When";
import { me } from "@/lib/api/server";
import { INTERVIEW_KIND_LABELS } from "@/lib/applications";
import { requireLinkedAccount } from "@/lib/guard";
import { progressText } from "@/lib/prep";

export const metadata = { title: "Interview preparation" };

export default async function PrepPage() {
  await requireLinkedAccount("/prep");
  const overview = await me.prep();
  const { upcoming, plans } = overview;
  const active = plans.filter((plan) => plan.status === "active");
  const archived = plans.filter((plan) => plan.status !== "active");
  return (
    <>
      <PageHead
        title="Interview preparation"
        lede="Private to you. Plans, answers and practice are never shared or sent to Telegram."
        actions={
          <>
            <Link className="button button--secondary" href="/prep/answers/new">
              Write an answer
            </Link>
            <Link className="button" href="/prep/practice">
              Practise
            </Link>
          </>
        }
      />
      <div className="split">
        <div className="stack">
          <Panel title="Your plans" id="h-plans">
            {active.length === 0 ? (
              <EmptyState title={archived.length ? "No active plans" : "No preparation plans yet"}>
                <p>
                  A plan turns a listing into a checklist, likely questions and practice. Open a{" "}
                  <Link href="/jobs">job</Link> or one of your{" "}
                  <Link href="/applications">applications</Link> and choose{" "}
                  <strong>Prepare for interview</strong>. You can prepare before you apply.
                </p>
              </EmptyState>
            ) : (
              <ul className="rows" aria-label="Your plans">
                {active.map((p) => (
                  <li key={p.id} className="plan-row">
                    <div>
                      <Link className="item__title" href={`/prep/${p.id}`}>
                        {p.title}
                      </Link>
                      <p className="small muted">
                        {progressText(p.progress)}, {p.progress.answered} of {p.progress.questions}{" "}
                        questions answered
                        {p.interview ? (
                          <>
                            . Interview <When mid iso={p.interview.scheduled_at} />
                          </>
                        ) : null}
                      </p>
                    </div>
                    <Meter
                      value={p.progress.tasks_done}
                      max={p.progress.tasks_total}
                      label={`Checklist for ${p.title}`}
                      text={progressText(p.progress)}
                      hideLabel
                    />
                  </li>
                ))}
              </ul>
            )}
            {archived.length ? (
              <details>
                <summary>Archived plans ({archived.length})</summary>
                <ul className="rows" aria-label="Archived plans">
                  {archived.map((p) => (
                    <li key={p.id} className="stack stack--tight">
                      <Link className="item__title" href={`/prep/${p.id}`}>
                        {p.title}
                      </Link>
                      <PlanProgress plan={p} />
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
          </Panel>
        </div>
        <div className="stack">
          <Panel title="Upcoming interviews" id="h-upcoming">
            {upcoming.length === 0 ? (
              <p className="small muted">
                No interviews in the next 30 days. Add one to an{" "}
                <Link href="/applications">application</Link> and it will appear here.
              </p>
            ) : (
              <ul className="rows" aria-label="Upcoming interviews">
                {upcoming.map((u) => (
                  <li key={u.interview_id} className="with-when with-when--top">
                    <DateLeaf iso={u.scheduled_at} />
                    <div className="stack stack--tight small">
                      <div>
                        <strong className="item__title">{u.job_title}</strong>
                        <p className="muted">
                          {u.company_name}, {INTERVIEW_KIND_LABELS[u.kind] ?? u.kind},{" "}
                          <When iso={u.scheduled_at} />
                        </p>
                      </div>
                      {u.plan_id && u.progress ? (
                        <p>
                          <Link href={`/prep/${u.plan_id}`}>Preparation</Link>:{" "}
                          {progressText(u.progress)}
                        </p>
                      ) : (
                        <PrepStartButton
                          target={{ interview_id: u.interview_id }}
                          label="Start preparing"
                          className="button button--small"
                        />
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel title="What you have built" id="h-built">
            <dl className="counts">
              <div>
                <dt>
                  <Link href="/prep/answers">Answers in your library</Link>
                </dt>
                <dd>{overview.answers}</dd>
              </div>
              <div>
                <dt>
                  <Link href="/prep/practice">Practice sessions</Link>
                </dt>
                <dd>{overview.practice_sessions}</dd>
              </div>
            </dl>
          </Panel>
        </div>
      </div>
    </>
  );
}
