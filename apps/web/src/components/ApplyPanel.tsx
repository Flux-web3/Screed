"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { OPENED } from "@/components/CountApplyClicks";
import type { CareerDocument, JobApplicationStatus } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { KIND_LABELS } from "@/lib/documents";
import { haptic } from "@/lib/telegram";

const start = (jobId: string) =>
  api<JobApplicationStatus>("me/applications/start", {
    method: "POST",
    body: { job_id: jobId },
    keepalive: true,
  });

/**
 * What belongs to applying, on the job's own page: the profile that has to be finished
 * first, the documents for this job, and whether the application was sent. Opening the
 * original advert tracks the job; only the user can say that they applied.
 */
export function ApplyPanel({
  jobId,
  application,
  documents,
  setup,
}: {
  jobId: string;
  application: JobApplicationStatus | null;
  documents: Pick<CareerDocument, "id" | "kind">[];
  /** Required setup steps, when some are missing. */
  setup: { done: number; total: number } | null;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState<"documents" | "applied" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [later, setLater] = useState(false);
  const opened = useRef(false);

  useEffect(() => {
    if (setup) return;
    const track = (event: Event) => {
      if (event.type === "auxclick" && (event as MouseEvent).button !== 1) return;
      const link = event.target instanceof Element ? event.target.closest("#job-apply") : null;
      if (!link) return;
      opened.current = true;
      setLater(false);
      start(jobId)
        .then(() => router.refresh())
        .catch(() => {}); // The advert opens either way; "Track" is still there.
    };
    // Back from the advert: ask whether the application was sent.
    const back = () => {
      if (opened.current && document.visibilityState === "visible") router.refresh();
    };
    const events = ["click", "auxclick", OPENED];
    events.forEach((name) => document.addEventListener(name, track));
    document.addEventListener("visibilitychange", back);
    return () => {
      events.forEach((name) => document.removeEventListener(name, track));
      document.removeEventListener("visibilitychange", back);
    };
  }, [jobId, router, setup]);

  async function run(kind: "documents" | "applied", work: () => Promise<unknown>) {
    setBusy(kind);
    setError(null);
    try {
      await work();
      haptic("success");
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  if (setup)
    return (
      <section className="panel apply-panel" aria-labelledby="apply-title">
        <h2 id="apply-title">Finish your profile to apply</h2>
        <p className="small">
          {setup.done} of {setup.total} steps are done. SCREED uses your profile for the resume and
          cover letter for this job. You come back here afterwards.
        </p>
        <Link className="button button--small tag--fit" href={`/onboarding?job=${jobId}`}>
          Finish your profile
        </Link>
      </section>
    );

  const kinds = ["resume", "cover_letter"] as const;
  const complete = kinds.every((kind) => documents.some((d) => d.kind === kind));
  const asking = application?.status === "started" && !later;
  return (
    <section className="panel apply-panel" aria-labelledby="apply-title">
      <h2 id="apply-title">Resume and cover letter for this job</h2>
      {documents.length ? (
        <ul className="list-plain row" aria-label="Documents for this job">
          {kinds.flatMap((kind) =>
            documents
              .filter((d) => d.kind === kind)
              .slice(0, 1)
              .map((d) => (
                <li key={d.id}>
                  <Link
                    className="button button--small button--secondary"
                    href={`/documents/${d.id}`}
                  >
                    Open {(KIND_LABELS[kind] ?? kind).toLowerCase()}
                  </Link>
                </li>
              )),
          )}
        </ul>
      ) : null}
      {complete ? (
        <p className="small muted">Check them and get the PDFs before you apply.</p>
      ) : (
        <>
          <p className="small muted">
            Made from your profile and this advert. Check them, change what you like and get the
            PDFs before you apply. Nothing is sent to the employer.
          </p>
          <button
            type="button"
            className="button button--small tag--fit"
            disabled={busy !== null}
            onClick={() =>
              void run("documents", async () => {
                const app = application ?? (await start(jobId));
                await api(`me/documents/applications/${app.application_id}/prepare`, {
                  method: "POST",
                });
              })
            }
          >
            {busy === "documents" ? "Building…" : "Create resume and cover letter"}
          </button>
        </>
      )}
      <div aria-live="polite">
        {asking && application ? (
          <div className="notice row row--between">
            <span>
              This job is in your <Link href="/applications">applications</Link>. Did you apply?
            </span>
            <span className="row">
              <button
                type="button"
                className="button button--small"
                disabled={busy !== null}
                onClick={() =>
                  void run("applied", () =>
                    api(`me/applications/${application.application_id}`, {
                      method: "PATCH",
                      body: { status: "applied" },
                    }),
                  )
                }
              >
                Yes, I applied
              </button>
              <button
                type="button"
                className="button button--small button--ghost"
                onClick={() => setLater(true)}
              >
                Not yet
              </button>
            </span>
          </div>
        ) : null}
      </div>
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
    </section>
  );
}
