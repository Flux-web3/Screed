"use client";

import { useState } from "react";

import { api, errorMessage } from "@/lib/client";

export function SaveJobButton({
  jobId,
  initiallySaved,
}: {
  jobId: string;
  initiallySaved: boolean;
}) {
  const [saved, setSaved] = useState(initiallySaved);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <span className="row">
      <button
        type="button"
        className={`button button--small ${saved ? "button--secondary" : ""}`}
        aria-pressed={saved}
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            await api(`me/saved-jobs/${jobId}`, { method: saved ? "DELETE" : "PUT" });
            setSaved(!saved);
          } catch (caught) {
            setError(errorMessage(caught));
          } finally {
            setBusy(false);
          }
        }}
      >
        {saved ? "Saved ✓" : "Save job"}
      </button>
      <span aria-live="polite" className="small">
        {error ? <span style={{ color: "var(--color-danger)" }}>{error}</span> : null}
      </span>
    </span>
  );
}
