import Link from "next/link";

import { DocumentCreateButton } from "@/components/DocumentCreate";
import { Icon } from "@/components/Icon";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import type { CareerDocument } from "@/lib/api/types";
import { KIND_LABELS } from "@/lib/documents";
import { formatDate } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Documents" };

function DocumentRow({ doc }: { doc: CareerDocument }) {
  return (
    <li className="item">
      <Icon name="documents" />
      <div className="item__main">
        <Link className="item__title" href={`/documents/${doc.id}`}>
          {doc.title}
        </Link>
        <p className="small muted">
          {doc.job_title
            ? `For ${doc.job_title}${doc.company_name ? ` at ${doc.company_name}` : ""}`
            : "General version"}
          . Version {doc.latest_version}, updated {formatDate(doc.updated_at)}
        </p>
      </div>
      <span className="badge">{KIND_LABELS[doc.kind] ?? doc.kind}</span>
    </li>
  );
}

export default async function DocumentsPage() {
  await requireLinkedAccount("/documents");
  const documents = await me.documents();
  const active = documents.filter((d) => d.status !== "archived");
  const archived = documents.filter((d) => d.status === "archived");
  return (
    <>
      <PageHead
        title="Documents"
        lede="Tailored resumes and cover letters, built from your own profile. Private to you: never shared, and every version is kept. A PDF goes to your Telegram chat only when you ask for it. Two pages at most."
        actions={
          <>
            <DocumentCreateButton
              body={{ kind: "cover_letter" }}
              label="New general cover letter"
              className="button button--secondary"
            />
            <DocumentCreateButton body={{ kind: "resume" }} label="New general resume" />
          </>
        }
      />
      {documents.length === 0 ? (
        <EmptyState title="No documents yet">
          <p>
            Documents only use what your <Link href="/profile">profile</Link> records, so complete
            it first. Then open one of your <Link href="/applications">applications</Link> to create
            a resume or cover letter tailored to that job.
          </p>
        </EmptyState>
      ) : (
        <div className="stack">
          <p className="small muted">
            To tailor one to a specific job, open the <Link href="/applications">application</Link>{" "}
            and create it there.
          </p>
          <ul className="panel panel--flush rows" aria-label="Documents">
            {active.map((d) => (
              <DocumentRow key={d.id} doc={d} />
            ))}
          </ul>
          {archived.length ? (
            <details>
              <summary>Archived ({archived.length})</summary>
              <ul className="panel panel--flush rows" aria-label="Archived documents">
                {archived.map((d) => (
                  <DocumentRow key={d.id} doc={d} />
                ))}
              </ul>
            </details>
          ) : null}
        </div>
      )}
    </>
  );
}
