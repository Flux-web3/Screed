"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, errorMessage } from "@/lib/client";
import { haptic } from "@/lib/telegram";

import { Icon } from "./Icon";

/** "Not interested" on the job's own page, and the way back. */
export function HideJobToggle({
  jobId,
  hidden,
  className = "button button--secondary",
}: {
  jobId: string;
  hidden: boolean;
  className?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      <button
        type="button"
        className={className}
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            await api(`me/hidden-jobs/${jobId}`, { method: hidden ? "DELETE" : "PUT" });
            haptic("select");
            router.refresh();
          } catch (caught) {
            setError(errorMessage(caught));
          } finally {
            setBusy(false);
          }
        }}
      >
        {hidden ? null : <Icon name="close" small />}
        {hidden ? "Show again" : "Not interested"}
      </button>
      {error ? (
        <span className="error-text small" role="alert">
          {error}
        </span>
      ) : null}
    </>
  );
}
