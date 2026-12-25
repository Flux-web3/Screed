"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import type { ApplicationDetail, ResumeOut } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";

import { Fold } from "./Fold";

/** Record which imported resume (and profile version) was sent with an application. */
export function ApplicationMaterials({
  app,
  resumes,
}: {
  app: ApplicationDetail;
  resumes: ResumeOut[];
}) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(resumeId: string, recordVersion: boolean) {
    setBusy(true);
    setError(null);
    try {
      await api(`me/applications/${app.id}/materials`, {
        method: "PUT",
        body: { resume_document_id: resumeId || null, record_profile_version: recordVersion },
      });
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const usable = resumes.filter((r) => r.status !== "failed");
  return (
    <section className="panel" aria-labelledby="materials-title">
      <Fold id="materials-title" title="Resume and profile used">
        <p className="small">
          {app.resume_name ? (
            <>
              Resume: <strong>{app.resume_name}</strong>
            </>
          ) : (
            "No resume recorded."
          )}
          {app.profile_version ? `. Profile version ${app.profile_version}` : ""}
        </p>
        <div className="row">
          <label className="visually-hidden" htmlFor="materials-resume">
            Resume used
          </label>
          <select
            id="materials-resume"
            defaultValue={app.resume_document_id ?? ""}
            disabled={busy}
            onChange={(e) => void save(e.target.value, true)}
          >
            <option value="">No resume</option>
            {usable.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label || r.filename}
              </option>
            ))}
          </select>
          <button
            className="button button--small button--secondary"
            type="button"
            disabled={busy}
            onClick={() => void save(app.resume_document_id ?? "", true)}
          >
            Record current profile version
          </button>
        </div>
        {usable.length === 0 ? (
          <p className="small muted">
            <Link href="/profile/resume">Import a resume</Link> to record which one you used.
          </p>
        ) : null}
        {error ? (
          <p className="notice notice--error" role="alert">
            {error}
          </p>
        ) : null}
      </Fold>
    </section>
  );
}
