"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { PrepPlanDetail } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";

type Target = { job_id: string } | { application_id: string } | { interview_id: string };

/** Starts a preparation plan for a job, an application or one interview. */
export function PrepStartButton({
  target,
  label = "Prepare for interview",
  className = "button",
}: {
  target: Target;
  label?: string;
  className?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const plan = await api<PrepPlanDetail>("me/prep/plans", { method: "POST", body: target });
      router.push(`/prep/${plan.id}`);
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  return (
    <span className="stack" style={{ gap: 4 }}>
      <button type="button" className={className} onClick={() => void start()} disabled={busy}>
        {busy ? "Preparing…" : label}
      </button>
      {error && (
        <span role="alert" className="notice notice--error small">
          {error}
        </span>
      )}
    </span>
  );
}
