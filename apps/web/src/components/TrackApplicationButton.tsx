"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ApiError } from "@/lib/api/errors";
import type { ApplicationDetail } from "@/lib/api/types";
import { statusLabel } from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";

/**
 * Track a catalogue job as an application, or show its current status. From the
 * job page it starts at Preparing: the user says when it was sent.
 */
export function TrackApplicationButton({
  jobId,
  fromSaved = false,
  existing,
}: {
  jobId: string;
  fromSaved?: boolean;
  existing: { application_id: string; status: string; archived?: boolean } | null;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (existing) {
    return (
      <Link
        className="button button--small button--secondary"
        href={`/applications/${existing.application_id}`}
      >
        <span>
          <span className="job-bar__long">Application: </span>
          {statusLabel(existing.status)}
          {existing.archived ? <span className="job-bar__long"> (archived)</span> : null}
        </span>
      </Link>
    );
  }
  return (
    <span className="row">
      <button
        type="button"
        className="button button--small"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            const created = await api<ApplicationDetail>("me/applications", {
              method: "POST",
              body: {
                job_id: jobId,
                from_saved: fromSaved || undefined,
                status: fromSaved ? "applied" : "preparing",
              },
            });
            router.push(`/applications/${created.id}`);
          } catch (caught) {
            const id = caught instanceof ApiError ? caught.extra.existing_application_id : null;
            if (typeof id === "string" && id) router.push(`/applications/${id}`);
            else setError(errorMessage(caught));
          } finally {
            setBusy(false);
          }
        }}
      >
        {fromSaved ? (
          "Mark as applied"
        ) : (
          <span>
            Track<span className="job-bar__long"> application</span>
          </span>
        )}
      </button>
      <span aria-live="polite" className="small">
        {error ? <span className="error-text">{error}</span> : null}
      </span>
    </span>
  );
}
