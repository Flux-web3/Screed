import Link from "next/link";

import { ResumeUpload } from "@/components/ResumeUpload";
import { PageHead, Panel } from "@/components/ui";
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
    <>
      <PageHead
        title="Resume import"
        lede="Upload a resume, check what was found, and keep only what is right."
      />
      <div className="split">
        <div className="stack">
          <ResumeUpload />
          <section aria-labelledby="imports-title" className="panel">
            <h2 id="imports-title">Your imports</h2>
            {resumes.length === 0 ? (
              <p className="muted small">No resumes imported yet.</p>
            ) : (
              <ul className="rows">
                {resumes.map((r) => (
                  <li key={r.id} className="item">
                    <div className="item__main">
                      <Link className="item__title" href={`/profile/resume/${r.id}`}>
                        {r.label || r.filename}
                      </Link>
                      <div className="small muted">
                        {r.file_type.toUpperCase()}, {formatDateTime(r.created_at)}
                        {r.status === "parsed" ? `, ${r.counts.pending} items to review` : ""}
                      </div>
                    </div>
                    <span
                      className={`badge ${r.status === "reviewed" ? "badge--strong" : r.status === "parsed" ? "badge--warn" : "badge--closed"}`}
                    >
                      {STATUS[r.status]}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
        <Panel title="How it works" id="how-title">
          <ol className="flow">
            <li>
              <b>Read</b>
              <p>Text is extracted on the server with fixed rules. No AI service is involved.</p>
            </li>
            <li>
              <b>Review</b>
              <p>You accept, correct or reject each item. Dates and levels are never guessed.</p>
            </li>
            <li>
              <b>Keep</b>
              <p>Only accepted items enter your profile. Finishing a review deletes the rest.</p>
            </li>
          </ol>
        </Panel>
      </div>
    </>
  );
}
