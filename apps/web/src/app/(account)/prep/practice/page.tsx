import Link from "next/link";

import { PracticeStart } from "@/components/PracticeStart";
import { PageHead, Panel } from "@/components/ui";
import { me } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Practice" };

export default async function PracticePage() {
  await requireLinkedAccount("/prep/practice");
  const [sessions, overview] = await Promise.all([me.practiceSessions(), me.prep()]);
  return (
    <>
      <PageHead
        title="Practice"
        lede="Answer in writing, one question at a time, then rate yourself against a fixed rubric. SCREED never scores you."
      />
      <div className="split split--start">
        <PracticeStart plans={overview.plans.map((p) => ({ id: p.id, title: p.title }))} />
        <Panel title="History" id="h-history">
          {sessions.length === 0 ? (
            <p className="small muted">No practice sessions yet.</p>
          ) : (
            <ul className="rows" aria-label="Practice history">
              {sessions.map((s) => (
                <li key={s.id} className="item">
                  <div className="item__main">
                    <Link className="item__title" href={`/prep/practice/${s.id}`}>
                      {s.title}
                    </Link>
                    <p className="small muted">
                      {formatDateTime(s.created_at)}, {s.answered} of {s.total} answered
                    </p>
                  </div>
                  <span className={`badge ${s.status === "completed" ? "badge--strong" : ""}`}>
                    {s.status === "completed" ? "Finished" : "In progress"}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </>
  );
}
