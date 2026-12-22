"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { DocumentCreateButton } from "@/components/DocumentCreate";
import type { ApplicationDetail, ApplicationDocument, CareerDocument } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { KIND_LABELS } from "@/lib/documents";

const KINDS = ["resume", "cover_letter"] as const;

/**
 * Documents for one application: create tailored ones, reuse earlier ones, and
 * record which version was submitted (kept even after later edits).
 */
export function ApplicationDocuments({
  app,
  documents,
  allDocuments,
  selection,
}: {
  app: ApplicationDetail;
  documents: CareerDocument[];
  allDocuments: CareerDocument[];
  selection: ApplicationDocument[];
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  async function call(path: string, init: Parameters<typeof api>[1], done: string) {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await api(path, init);
      setStatus(done);
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card stack" aria-labelledby="docs-title" style={{ gap: 10 }}>
      <h2 id="docs-title" style={{ fontSize: "1rem", margin: 0 }}>
        Resume and cover letter
      </h2>
      <p className="small muted" style={{ margin: 0 }}>
        Built from your own profile and this listing. Nothing is sent anywhere.
      </p>
      {error && (
        <p role="alert" className="notice notice--error small">
          {error}
        </p>
      )}
      {status && (
        <p role="status" className="notice notice--success small">
          {status}
        </p>
      )}
      {KINDS.map((kind) => {
        const mine = documents.filter((d) => d.kind === kind);
        const chosen = selection.find((s) => s.kind === kind);
        const others = allDocuments.filter((d) => d.kind === kind && d.application_id !== app.id);
        const label = KIND_LABELS[kind] ?? kind;
        const selectId = `submitted-${kind}`;
        return (
          <div key={kind} className="stack" style={{ gap: 6 }}>
            <h3 style={{ fontSize: "0.95rem", margin: 0 }}>{label}</h3>
            {mine.length > 0 ? (
              <ul
                className="stack"
                style={{ gap: 2 }}
                aria-label={`${label}s for this application`}
              >
                {mine.map((d) => (
                  <li key={d.id}>
                    <Link href={`/documents/${d.id}`}>{d.title}</Link>{" "}
                    <span className="small muted">· version {d.latest_version}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="small muted" style={{ margin: 0 }}>
                No {label.toLowerCase()} for this application yet.
              </p>
            )}
            <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
              <DocumentCreateButton
                body={{ kind, application_id: app.id }}
                label={`Create tailored ${label.toLowerCase()}`}
                className="button button--secondary button--small"
              />
              {others.length > 0 && (
                <ReuseForm kind={kind} others={others} applicationId={app.id} />
              )}
            </div>
            {[...mine, ...others].length > 0 && (
              <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <label htmlFor={selectId} className="small">
                  Submitted {label.toLowerCase()}
                </label>
                <select
                  id={selectId}
                  disabled={busy}
                  value={chosen?.version_id ?? ""}
                  onChange={(e) =>
                    void (e.target.value
                      ? call(
                          `me/documents/applications/${app.id}/${kind}`,
                          { method: "PUT", body: { version_id: e.target.value } },
                          "Recorded the submitted version.",
                        )
                      : call(
                          `me/documents/applications/${app.id}/${kind}`,
                          { method: "DELETE" },
                          "Cleared the submitted version.",
                        ))
                  }
                >
                  <option value="">Not recorded</option>
                  {chosen &&
                    ![...mine, ...others].some(
                      (d) => d.latest_version_id === chosen.version_id,
                    ) && (
                      <option value={chosen.version_id}>
                        {chosen.document_title} (version {chosen.version_number})
                      </option>
                    )}
                  {[...mine, ...others].map((d) => (
                    <option key={d.id} value={d.latest_version_id}>
                      {d.title} (version {d.latest_version})
                    </option>
                  ))}
                </select>
              </div>
            )}
            {chosen && (
              <p className="small" style={{ margin: 0 }}>
                Recorded:{" "}
                <Link href={`/documents/${chosen.document_id}/versions/${chosen.version_id}`}>
                  {chosen.document_title}, version {chosen.version_number}
                </Link>{" "}
                <span className="muted">
                  (profile version {chosen.profile_version},{" "}
                  {new Date(chosen.selected_at).toLocaleDateString()})
                </span>
              </p>
            )}
          </div>
        );
      })}
    </section>
  );
}

function ReuseForm({
  kind,
  others,
  applicationId,
}: {
  kind: string;
  others: CareerDocument[];
  applicationId: string;
}) {
  const [choice, setChoice] = useState("");
  const id = `reuse-${kind}`;
  return (
    <span className="row" style={{ gap: 6, alignItems: "flex-end", flexWrap: "wrap" }}>
      <label htmlFor={id} className="small stack" style={{ gap: 2 }}>
        Start from an earlier one
        <select id={id} value={choice} onChange={(e) => setChoice(e.target.value)}>
          <option value="">Choose…</option>
          {others.map((d) => (
            <option key={d.id} value={d.id}>
              {d.title}
            </option>
          ))}
        </select>
      </label>
      {choice && (
        <DocumentCreateButton
          body={{ based_on_id: choice, application_id: applicationId }}
          label="Copy for this application"
          className="button button--secondary button--small"
        />
      )}
    </span>
  );
}
