import Link from "next/link";

import { DocumentCreateButton } from "@/components/DocumentCreate";
import { me } from "@/lib/api/server";
import { KIND_LABELS } from "@/lib/documents";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Documents" };

export default async function DocumentsPage() {
  await requireLinkedAccount("/documents");
  const documents = await me.documents();
  return (
    <div className="stack" style={{ gap: 20 }}>
      <div>
        <h1>Documents</h1>
        <p className="small muted">
          Tailored resumes and cover letters, built from your own profile. Private to you: never
          shared, never sent to Telegram, and every version is kept.
        </p>
      </div>

      <section className="card stack" aria-labelledby="h-new" style={{ gap: 8 }}>
        <h2 id="h-new" style={{ fontSize: "1.1rem", margin: 0 }}>
          Start a document
        </h2>
        <p className="small muted" style={{ margin: 0 }}>
          For a specific job, open one of your <Link href="/applications">applications</Link> and
          create it there. Or start a general version:
        </p>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <DocumentCreateButton body={{ kind: "resume" }} label="New general resume" />
          <DocumentCreateButton
            body={{ kind: "cover_letter" }}
            label="New general cover letter"
            className="button button--secondary"
          />
        </div>
      </section>

      <section className="stack" aria-labelledby="h-list" style={{ gap: 8 }}>
        <h2 id="h-list" style={{ fontSize: "1.1rem", margin: 0 }}>
          Your documents
        </h2>
        {documents.length === 0 ? (
          <p className="small muted">
            No documents yet. Documents only use what your <Link href="/profile">profile</Link>{" "}
            records, so complete it first, then open an application to create a tailored resume or
            cover letter.
          </p>
        ) : (
          <ul
            className="stack"
            style={{ gap: 8, listStyle: "none", padding: 0 }}
            aria-label="Documents"
          >
            {documents.map((d) => (
              <li key={d.id} className="card">
                <Link href={`/documents/${d.id}`}>
                  <strong>{d.title}</strong>
                </Link>
                <div className="small muted">
                  {KIND_LABELS[d.kind]} · version {d.latest_version} · updated{" "}
                  {new Date(d.updated_at).toLocaleDateString()}
                  {d.job_title ? ` · for ${d.job_title}` : " · general"}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
