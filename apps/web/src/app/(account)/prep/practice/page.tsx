import Link from "next/link";

import { PracticeStart } from "@/components/PracticeStart";
import { PrepNav } from "@/components/PrepNav";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Practice" };

export default async function PracticePage() {
  await requireLinkedAccount("/prep/practice");
  const [sessions, overview] = await Promise.all([me.practiceSessions(), me.prep()]);
  return (
    <div className="stack" style={{ gap: 16 }}>
      <h1>Practice</h1>
      <PrepNav />
      <PracticeStart plans={overview.plans.map((p) => ({ id: p.id, title: p.title }))} />
      <section className="stack" aria-labelledby="h-history">
        <h2 id="h-history" style={{ fontSize: "1.1rem", margin: 0 }}>
          History
        </h2>
        {sessions.length === 0 ? (
          <p className="small muted">No practice sessions yet.</p>
        ) : (
          <ul
            className="stack"
            style={{ gap: 8, listStyle: "none", padding: 0 }}
            aria-label="Practice history"
          >
            {sessions.map((s) => (
              <li key={s.id} className="card">
                <Link href={`/prep/practice/${s.id}`}>
                  <strong>{s.title}</strong>
                </Link>
                <div className="small muted">
                  {new Date(s.created_at).toLocaleString()} · {s.answered}/{s.total} answered ·{" "}
                  {s.status === "completed" ? "Finished" : "In progress"}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
