import Link from "next/link";

import { PrepNav } from "@/components/PrepNav";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { progressShare, progressText } from "@/lib/prep";

export const metadata = { title: "Interview preparation" };

export default async function PrepPage() {
  await requireLinkedAccount("/prep");
  const overview = await me.prep();
  return (
    <div className="stack" style={{ gap: 20 }}>
      <div>
        <h1>Interview preparation</h1>
        <p className="small muted">
          Private to you. Plans, answers and practice are never shared or sent to Telegram.
        </p>
      </div>
      <PrepNav />

      <section className="stack" aria-labelledby="h-upcoming">
        <h2 id="h-upcoming" style={{ fontSize: "1.1rem", margin: 0 }}>
          Upcoming interviews
        </h2>
        {overview.upcoming.length === 0 ? (
          <p className="small muted">
            No interviews in the next 30 days. Add one to an{" "}
            <Link href="/applications">application</Link> and it will appear here.
          </p>
        ) : (
          <ul
            className="stack"
            style={{ gap: 8, listStyle: "none", padding: 0 }}
            aria-label="Upcoming interviews"
          >
            {overview.upcoming.map((u) => (
              <li key={u.interview_id} className="card">
                <strong>{u.job_title}</strong> · {u.company_name}
                <div className="small">
                  {new Date(u.scheduled_at).toLocaleString()} · {u.kind}
                </div>
                {u.plan_id && u.progress ? (
                  <div className="small">
                    <Link href={`/prep/${u.plan_id}`}>Preparation</Link>: {progressText(u.progress)}
                  </div>
                ) : (
                  <div className="small">
                    No plan yet.{" "}
                    <Link href={`/applications/${u.application_id}`}>Open the application</Link> to
                    start one.
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="stack" aria-labelledby="h-plans">
        <h2 id="h-plans" style={{ fontSize: "1.1rem", margin: 0 }}>
          Your plans
        </h2>
        {overview.plans.length === 0 ? (
          <div className="card">
            <p style={{ marginTop: 0 }}>No preparation plans yet.</p>
            <p className="small">
              Open a <Link href="/jobs">job</Link> or one of your{" "}
              <Link href="/applications">applications</Link> and choose{" "}
              <strong>Prepare for interview</strong>. You can prepare before you apply.
            </p>
          </div>
        ) : (
          <ul
            className="stack"
            style={{ gap: 8, listStyle: "none", padding: 0 }}
            aria-label="Your plans"
          >
            {overview.plans.map((p) => (
              <li key={p.id} className="card stack" style={{ gap: 4 }}>
                <Link href={`/prep/${p.id}`}>
                  <strong>{p.title}</strong>
                </Link>
                <progress
                  max={1}
                  value={progressShare(p.progress)}
                  aria-label={`Progress for ${p.title}`}
                />
                <span className="small">
                  {progressText(p.progress)} · {p.progress.answered}/{p.progress.questions}{" "}
                  questions answered
                  {p.interview
                    ? ` · Interview ${new Date(p.interview.scheduled_at).toLocaleDateString()}`
                    : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <p className="small muted">
        {overview.answers} answer(s) in your library · {overview.practice_sessions} practice
        session(s).
      </p>
    </div>
  );
}
