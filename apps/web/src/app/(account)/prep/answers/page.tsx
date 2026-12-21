import Link from "next/link";

import { PrepNav } from "@/components/PrepNav";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Answer library" };

export default async function AnswersPage() {
  await requireLinkedAccount("/prep/answers");
  const answers = await me.starAnswers();
  return (
    <div className="stack" style={{ gap: 16 }}>
      <h1>Answer library</h1>
      <PrepNav />
      <p className="small muted">
        STAR answers (situation, task, action, result) you can reuse across interviews. Write only
        what really happened; coaching notes point out what is missing but never fill it in.
      </p>
      <p>
        <Link className="button" href="/prep/answers/new">
          New answer
        </Link>
      </p>
      {answers.length === 0 ? (
        <p className="card">No answers yet. Start with a story you are proud of.</p>
      ) : (
        <ul
          className="stack"
          style={{ gap: 8, listStyle: "none", padding: 0 }}
          aria-label="Your answers"
        >
          {answers.map((a) => (
            <li key={a.id} className="card">
              <Link href={`/prep/answers/${a.id}`}>
                <strong>{a.title}</strong>
              </Link>
              <div className="small muted">
                {a.plan_id ? "Job-specific version" : "Library answer"}
                {a.competencies.length ? ` · ${a.competencies.join(", ")}` : ""} · Updated{" "}
                {new Date(a.updated_at).toLocaleDateString()}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
