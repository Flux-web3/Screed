import Link from "next/link";

import { ResumeUpload } from "@/components/ResumeUpload";
import { me } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Resume import" };

const STATUS: Record<string, string> = {
  parsed: "Waiting for review",
  failed: "Could not be read",
  reviewed: "Reviewed",
};

export default async function ResumesPage() {
  await requireLinkedAccount("/profile/resume");
  const resumes = await me.resumes();
  return (
    <div className="stack">
      <ResumeUpload />
      <section aria-labelledby="imports-title" className="stack">
        <h2 id="imports-title" style={{ fontSize: "1.1rem", margin: 0 }}>
          Your imports
        </h2>
        {resumes.length === 0 ? (
          <p className="muted small">No resumes imported yet.</p>
        ) : (
          <ul className="list-plain stack">
            {resumes.map((r) => (
              <li key={r.id} className="card row" style={{ justifyContent: "space-between" }}>
                <div>
                  <Link href={`/profile/resume/${r.id}`}>{r.label || r.filename}</Link>
                  <div className="small muted">
                    {r.file_type.toUpperCase()} · {formatDateTime(r.created_at)} ·{" "}
                    {STATUS[r.status]}
                    {r.status === "parsed" ? ` (${r.counts.pending} pending)` : ""}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      <p className="small muted">
        How it works: text is extracted on the server with fixed rules (no AI service), split into
        items you accept, correct or reject. Only accepted items enter your profile; finishing a
        review deletes the rest. Dates, levels and years are never guessed.
      </p>
    </div>
  );
}
