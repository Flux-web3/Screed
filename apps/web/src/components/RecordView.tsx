"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { api, errorMessage } from "@/lib/client";
import { haptic } from "@/lib/telegram";
import { markViewed } from "@/lib/viewed";

/**
 * Says that this job is on the screen, so lists label it "Viewed", and lets the user take
 * that back. The browser does it, not the server: a page loaded ahead of time has not been
 * opened.
 */
export function RecordView({ jobId }: { jobId: string }) {
  const [state, setState] = useState<"unknown" | "viewed" | "unviewed">("unknown");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const status = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    let here = true;
    api(`me/viewed-jobs/${jobId}`, { method: "PUT", keepalive: true })
      .then(() => {
        markViewed(jobId, true);
        if (here) setState("viewed");
      })
      .catch(() => {}); // Then it has no label.
    return () => {
      here = false;
    };
  }, [jobId]);

  async function unview() {
    setBusy(true);
    setError(null);
    try {
      await api(`me/viewed-jobs/${jobId}`, { method: "DELETE" });
      markViewed(jobId, false);
      setState("unviewed");
      haptic("select");
      status.current?.focus();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <p className="row small muted viewed-note">
      {state === "viewed" ? (
        <>
          <span>
            In your <Link href="/viewed">viewed jobs</Link>
          </span>
          <button type="button" className="linklike" disabled={busy} onClick={unview}>
            Mark as unviewed
          </button>
        </>
      ) : null}
      {/* Only the user's own change is announced, not that every job page records the visit. */}
      <span ref={status} tabIndex={-1} role="status">
        {state === "unviewed" ? "Marked as unviewed" : null}
      </span>
      {error ? (
        <span className="error-text" role="alert">
          {error}
        </span>
      ) : null}
    </p>
  );
}
