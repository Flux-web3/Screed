"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type DragEvent } from "react";

import type { ApplicationOut } from "@/lib/api/types";
import { JOB_STATE_LABELS, STATUSES, isUnsent, statusLabel } from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";
import { daysSince, formatDate } from "@/lib/format";
import { haptic } from "@/lib/telegram";

import { When } from "./When";

type Move = (app: ApplicationOut, status: string) => Promise<void>;
type DragProps = {
  draggable: true;
  onDragStart: (event: DragEvent) => void;
  onDragEnd: () => void;
  "data-dragging": boolean;
};

function Card({
  app,
  now,
  busy,
  move,
  drag,
  row = false,
}: {
  app: ApplicationOut;
  now: string;
  busy: boolean;
  move: Move;
  drag?: DragProps;
  row?: boolean;
}) {
  const overdue = app.next_follow_up_at && app.next_follow_up_at < now;
  return (
    <article
      data-stage={app.status}
      className={`app-card ${row ? "app-card--row" : ""}`}
      aria-label={`${app.job_title} at ${app.company_name}`}
      {...drag}
    >
      <div className="app-card__main">
        <h3>
          <Link href={`/applications/${app.id}`} draggable={false}>
            {app.job_title}
          </Link>
        </h3>
        <p>{app.company_name}</p>
        {row ? (
          <p className="small muted">
            {app.applied_on ? `Applied ${formatDate(app.applied_on)}` : "Not sent"}
            {app.location ? `, ${app.location}` : ""}
            {app.source ? `, via ${app.source}` : ""}
          </p>
        ) : null}
        {app.job_state && app.job_state.state !== "active" ? (
          <span className="badge badge--closed tag--fit">
            {JOB_STATE_LABELS[app.job_state.state]}
          </span>
        ) : null}
        {app.next_interview_at ? (
          <p className="app-card__due">
            Interview <When mid iso={app.next_interview_at} />
          </p>
        ) : null}
        {app.next_follow_up_at ? (
          <p className={overdue ? "app-card__due due" : "app-card__due"}>
            {isUnsent(app.status)
              ? overdue
                ? "Overdue, planned for "
                : "Planned for "
              : overdue
                ? "Follow-up overdue: "
                : "Follow up "}
            <When mid iso={app.next_follow_up_at} />
          </p>
        ) : null}
      </div>
      <div className="app-card__status">
        <label className="visually-hidden" htmlFor={`status-${app.id}`}>
          Status of {app.job_title} at {app.company_name}
        </label>
        <select
          id={`status-${app.id}`}
          value={app.status}
          // An archived application is read-only until it is restored.
          disabled={app.archived_at !== null}
          // Not `disabled`: that would drop keyboard focus in the middle of a move.
          aria-busy={busy}
          onChange={(event) => void move(app, event.target.value)}
        >
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {statusLabel(s)}
            </option>
          ))}
        </select>
        <span className="app-card__age">
          <span className="visually-hidden">In this stage: </span>
          {daysSince(app.status_changed_at, new Date(now))}
        </span>
      </div>
    </article>
  );
}

/**
 * The pipeline as a list or as a board. Cards can be dragged between stages with
 * a mouse; the status menu on every card does the same by touch, keyboard and
 * screen reader.
 */
export function ApplicationPipeline({
  items,
  view,
  now,
}: {
  items: ApplicationOut[];
  view: "list" | "board";
  now: string;
}) {
  const router = useRouter();
  // A move shows at once. It holds while the server still reports a status it
  // replaced (`from`), so a late refresh from one move cannot undo the next.
  const [moved, setMoved] = useState<Record<string, { to: string; from: string[] }>>({});
  const shown = (app: ApplicationOut) => {
    const entry = moved[app.id];
    return entry?.from.includes(app.status) ? entry.to : app.status;
  };
  const [busy, setBusy] = useState<string | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);

  // A card that changes column is a new element: give the keyboard its menu back.
  const refocus = useRef<string | null>(null);
  useEffect(() => {
    if (refocus.current && document.activeElement === document.body)
      document.getElementById(refocus.current)?.focus();
  }, [moved, items]);

  const move: Move = async (app, status) => {
    if (busy || status === app.status) return;
    const menu = `status-${app.id}`;
    refocus.current = document.activeElement?.id === menu ? menu : null;
    setBusy(app.id);
    setMessage(null);
    const before = moved;
    const reported = items.find((item) => item.id === app.id)?.status ?? app.status;
    const from = [...(before[app.id]?.from ?? []), reported, app.status];
    setMoved({ ...before, [app.id]: { to: status, from: from.filter((s) => s !== status) } });
    try {
      await api(`me/applications/${app.id}`, { method: "PATCH", body: { status } });
      haptic("success");
      setMessage({ text: `${app.job_title} moved to ${statusLabel(status)}.`, error: false });
      router.refresh();
    } catch (caught) {
      setMoved(before);
      setMessage({ text: errorMessage(caught), error: true });
    } finally {
      setBusy(null);
    }
  };

  const apps = items.map((app) => ({
    ...app,
    status: shown(app) as ApplicationOut["status"],
  }));
  const feedback = (
    <p aria-live="polite" className={`board-feedback ${message?.error ? "error-text" : "muted"}`}>
      {message?.text}
    </p>
  );

  if (view === "list") {
    return (
      <>
        <ul className="panel panel--flush rows" aria-label="Applications">
          {apps.map((app) => (
            <li key={app.id}>
              <Card app={app} now={now} busy={busy === app.id} move={move} row />
            </li>
          ))}
        </ul>
        {feedback}
      </>
    );
  }
  return (
    <>
      <div className="board board--full" role="list" aria-label="Applications by status">
        {STATUSES.map((status) => {
          const column = apps.filter((app) => app.status === status);
          return (
            <section
              key={status}
              role="listitem"
              aria-labelledby={`col-${status}`}
              className="board__col"
              data-stage={status}
              data-empty={column.length === 0}
              data-over={over === status}
              onDragOver={(event) => {
                if (!dragging) return;
                event.preventDefault();
                setOver(status);
              }}
              onDragLeave={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget as Node | null))
                  setOver(null);
              }}
              onDrop={(event) => {
                event.preventDefault();
                const app = apps.find((a) => a.id === dragging);
                setOver(null);
                setDragging(null);
                if (app) void move(app, status);
              }}
            >
              <h2 id={`col-${status}`}>
                {statusLabel(status)} <span className="muted num">({column.length})</span>
              </h2>
              {column.map((app) => (
                <Card
                  key={app.id}
                  app={app}
                  now={now}
                  busy={busy === app.id}
                  move={move}
                  drag={{
                    draggable: true,
                    "data-dragging": dragging === app.id,
                    onDragStart: (event) => {
                      event.dataTransfer.effectAllowed = "move";
                      event.dataTransfer.setData("text/plain", app.job_title);
                      setDragging(app.id);
                    },
                    onDragEnd: () => {
                      setDragging(null);
                      setOver(null);
                    },
                  }}
                />
              ))}
            </section>
          );
        })}
      </div>
      {feedback}
    </>
  );
}
