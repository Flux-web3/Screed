"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, errorMessage } from "@/lib/client";

export function RecalculateButton({
  preferenceId,
  label = "Recalculate matches",
}: {
  preferenceId: string;
  label?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  return (
    <span className="row">
      <button
        type="button"
        className="button button--secondary button--small"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setMessage(null);
          try {
            const result = await api<{ stored: number }>(
              `me/preferences/${preferenceId}/recalculate`,
              { method: "POST" },
            );
            setMessage(`Updated: ${result.stored} match${result.stored === 1 ? "" : "es"}.`);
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
