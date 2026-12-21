"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import type { ApplicationOut } from "@/lib/api/types";
import { JOB_STATE_LABELS, STATUSES, statusLabel } from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";
import { formatDate, formatDateTime } from "@/lib/format";

function QuickStatus({ app }: { app: ApplicationOut }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <span className="row" style={{ gap: 8 }}>
      <label className="visually-hidden" htmlFor={`status-${app.id}`}>
        Status of {app.job_title} at {app.company_name}
      </label>
      <select
        id={`status-${app.id}`}
        value={app.status}
        disabled={busy}
        onChange={async (e) => {
          setBusy(true);
          setError(null);
          try {
            await api(`me/applications/${app.id}`, {
              method: "PATCH",
              body: { status: e.target.value },
            });
            router.refresh();
          } catch (caught) {
            setError(errorMessage(caught));
          } finally {
            setBusy(false);
          }
        }}
      >
        {STATUSES.map((s) => (
          <option key={s} value={s}>
            {statusLabel(s)}
          </option>
        ))}
      </select>
      <span aria-live="polite" className="small">
        {error ? <span style={{ color: "var(--color-danger)" }}>{error}</span> : null}
      </span>
    </span>
  );
}

function Card({ app, now }: { app: ApplicationOut; now: string }) {
  const overdue = app.next_follow_up_at && app.next_follow_up_at < now;
  return (
    <article
      className="card stack"
      style={{ gap: 6 }}
      aria-label={`${app.job_title} at ${app.company_name}`}
    >
      <h3 style={{ margin: 0, fontSize: "1rem" }}>
        <Link href={`/applications/${app.id}`}>{app.job_title}</Link>
      </h3>
      <p style={{ margin: 0 }}>{app.company_name}</p>
      <p className="small muted" style={{ margin: 0 }}>
        Applied {formatDate(app.applied_on)}
        {app.location ? ` · ${app.location}` : ""}
        {app.source ? ` · ${app.source}` : ""}
      </p>
      {app.job_state && app.job_state.state !== "active" ? (
        <span className="badge badge--closed">{JOB_STATE_LABELS[app.job_state.state]}</span>
      ) : null}
      {app.next_interview_at ? (
        <p className="small" style={{ margin: 0 }}>
          Interview {formatDateTime(app.next_interview_at)}
        </p>
      ) : null}
      {app.next_follow_up_at ? (
        <p className="small" style={{ margin: 0 }}>
          {overdue ? <strong>Follow-up overdue: </strong> : "Follow up "}
          {formatDateTime(app.next_follow_up_at)}
        </p>
      ) : null}
      <QuickStatus app={app} />
    </article>
  );
}

/** The pipeline as a list or as a board grouped by status. */
export function ApplicationPipeline({
  items,
  view,
  now,
}: {
  items: ApplicationOut[];
  view: "list" | "board";
  now: string;
}) {
  if (view === "list") {
    return (
      <ul className="list-plain stack" aria-label="Applications">
        {items.map((app) => (
          <li key={app.id}>
            <Card app={app} now={now} />
          </li>
        ))}
      </ul>
    );
  }
  return (
    <div
      className="application-board"
      role="list"
      aria-label="Applications by status"
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
        gap: 12,
        alignItems: "start",
      }}
    >
      {STATUSES.map((status) => {
        const column = items.filter((app) => app.status === status);
        return (
          <section key={status} role="listitem" aria-labelledby={`col-${status}`} className="stack">
            <h2 id={`col-${status}`} style={{ fontSize: "1rem", margin: 0 }}>
              {statusLabel(status)} <span className="muted">({column.length})</span>
            </h2>
            {column.length === 0 ? <p className="small muted">None</p> : null}
            {column.map((app) => (
              <Card key={app.id} app={app} now={now} />
            ))}
          </section>
        );
      })}
    </div>
  );
}
