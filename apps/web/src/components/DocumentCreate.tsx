"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { CareerDocumentDetail } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";

type Body = {
  kind?: "resume" | "cover_letter";
  job_id?: string;
  application_id?: string;
  based_on_id?: string;
};

/** Creates a resume or cover letter from the profile (or a copy) and opens it. */
export function DocumentCreateButton({
  body,
  label,
  className = "button",
}: {
  body: Body;
  label: string;
  className?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const doc = await api<CareerDocumentDetail>("me/documents", { method: "POST", body });
      router.push(`/documents/${doc.id}`);
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  return (
    <span className="stack" style={{ gap: 4 }}>
      <button type="button" className={className} onClick={() => void create()} disabled={busy}>
        {busy ? "Building…" : label}
      </button>
      {error && (
        <span role="alert" className="notice notice--error small">
          {error}
        </span>
      )}
    </span>
  );
}
