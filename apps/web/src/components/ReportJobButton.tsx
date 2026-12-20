"use client";

import { useState } from "react";

import { api, errorMessage } from "@/lib/client";

const REASONS = [
  ["expired", "No longer available"],
  ["inaccurate", "Details are wrong"],
  ["duplicate", "Duplicate listing"],
  ["spam", "Spam or scam"],
  ["other", "Something else"],
] as const;

export function ReportJobButton({ jobId }: { jobId: string }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState<string>("expired");
  const [status, setStatus] = useState<string | null>(null);
  if (!open) {
    return (
      <button
        type="button"
        className="button button--small button--secondary"
        onClick={() => setOpen(true)}
      >
        Report a problem
      </button>
    );
  }
  return (
    <form
      className="row"
      aria-label="Report a problem with this job"
      onSubmit={async (event) => {
        event.preventDefault();
        try {
          await api(`jobs/${jobId}/report`, { method: "POST", body: { reason } });
          setStatus("Thanks. We will review this listing.");
        } catch (caught) {
          setStatus(errorMessage(caught));
        }
      }}
    >
      <label htmlFor="report-reason" className="visually-hidden">
        Reason
      </label>
      <select id="report-reason" value={reason} onChange={(event) => setReason(event.target.value)}>
        {REASONS.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <button type="submit" className="button button--small">
        Send report
      </button>
      <span role="status" className="small">
        {status}
      </span>
    </form>
  );
}
