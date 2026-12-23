import Link from "next/link";

import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { formatDate } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Answer library" };

const PARTS = [
  ["situation", "Situation"],
  ["task", "Task"],
  ["action", "Action"],
  ["result", "Result"],
] as const;

export default async function AnswersPage() {
  await requireLinkedAccount("/prep/answers");
  const answers = await me.starAnswers();
  return (
    <>
      <PageHead
        title="Answer library"
        lede="STAR answers (situation, task, action, result) you can reuse across interviews. Write only what really happened: coaching notes point out what is missing but never fill it in."
        actions={
          <Link className="button" href="/prep/answers/new">
            New answer
          </Link>
        }
      />
      {answers.length === 0 ? (
        <EmptyState title="No answers yet">
          <p>Start with a story you are proud of. A title is enough to save a draft.</p>
        </EmptyState>
      ) : (
        <ul className="panel panel--flush rows" aria-label="Your answers">
          {answers.map((a) => {
            const written = PARTS.filter(([key]) => a[key]);
            return (
              <li key={a.id} className="item">
                <div className="item__main">
                  <Link className="item__title" href={`/prep/answers/${a.id}`}>
                    {a.title}
                  </Link>
                  <p className="small muted">
                    {a.plan_id ? "Job-specific version" : "Library answer"}
                    {a.competencies.length ? `, ${a.competencies.join(", ")}` : ""}. Updated{" "}
                    {formatDate(a.updated_at)}
                  </p>
                </div>
                <span
                  className="star-parts"
                  role="img"
                  aria-label={`${written.length} of 4 parts written`}
                >
                  {PARTS.map(([key, label]) => (
                    <span key={key} className="tick" data-status={a[key] ? "done" : "todo"}>
                      {label[0]}
                    </span>
                  ))}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
