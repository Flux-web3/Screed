"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, errorMessage } from "@/lib/client";

export function RecalculateButton({
  preferenceId,
  label = "Recalculate matches",
  className = "",
}: {
  preferenceId: string;
  label?: string;
  className?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  return (
    <span className={`row ${className}`.trim()}>
      <button
        type="button"
        className="button button--secondary button--small"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setMessage(null);
          try {
            const result = await api<{ shown: number }>(
              `me/preferences/${preferenceId}/recalculate`,
              { method: "POST" },
            );
            setMessage(`Updated: ${result.shown} match${result.shown === 1 ? "" : "es"}.`);
            router.refresh();
          } catch (caught) {
            setMessage(errorMessage(caught));
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Recalculating…" : label}
      </button>
      <span role="status" aria-live="polite" className="small">
        {message}
      </span>
    </span>
  );
}
