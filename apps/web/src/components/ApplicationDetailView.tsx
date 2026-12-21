"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";

import type { ApplicationDetail, InterviewOut } from "@/lib/api/types";
import {
  EVENT_LABELS,
  INTERVIEW_KINDS,
  INTERVIEW_KIND_LABELS,
  JOB_STATE_LABELS,
  STATUSES,
  isoToLocalInput,
  localInputToIso,
  statusLabel,
} from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";
import { formatDate, formatDateTime } from "@/lib/format";

type Send = (path: string, method: string, body?: unknown) => Promise<boolean>;

function useSend(id: string): [Send, boolean, string | null, string | null] {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const send: Send = async (path, method, body) => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      await api(`me/applications/${id}${path}`, { method, body });
      setDone("Saved.");
      router.refresh();
      return true;
    } catch (caught) {
      setError(errorMessage(caught));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return [send, busy, error, done];
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card stack" aria-label={title}>
      <h2 style={{ fontSize: "1.1rem", margin: 0 }}>{title}</h2>
      {children}
    </section>
  );
}

function formValues(form: HTMLFormElement): Record<string, string | null> {
  const out: Record<string, string | null> = {};
  new FormData(form).forEach((value, key) => {
    const v = String(value).trim();
    out[key] = v === "" ? null : v;
  });
  return out;
}

function InterviewRow({
  interview,
  send,
  busy,
}: {
  interview: InterviewOut;
  send: Send;
  busy: boolean;
}) {
  return (
    <li
      className="stack"
      style={{ gap: 4, borderBottom: "1px solid var(--color-border, #ddd)", paddingBottom: 8 }}
    >
      <strong>
        {formatDateTime(interview.scheduled_at)} ·{" "}
        {INTERVIEW_KIND_LABELS[interview.kind] ?? interview.kind}
      </strong>
      <span className="small">
        Status: {interview.status}
        {interview.duration_minutes ? ` · ${interview.duration_minutes} min` : ""}
        {interview.interviewer ? ` · with ${interview.interviewer}` : ""}
      </span>
      {interview.location ? <span className="small">Where: {interview.location}</span> : null}
      {interview.preparation ? (
        <span className="small description">Preparation: {interview.preparation}</span>
      ) : null}
      {interview.notes ? <span className="small description">Notes: {interview.notes}</span> : null}
      {interview.status === "scheduled" ? (
        <span className="row">
          <button
            type="button"
            className="button button--small button--secondary"
            disabled={busy}
            onClick={() => send(`/interviews/${interview.id}`, "PATCH", { status: "completed" })}
          >
            Mark completed
          </button>
          <button
            type="button"
            className="button button--small button--secondary"
            disabled={busy}
            onClick={() => send(`/interviews/${interview.id}`, "PATCH", { status: "cancelled" })}
          >
            Cancel interview
          </button>
        </span>
      ) : null}
    </li>
  );
}

export function ApplicationDetailView({ app }: { app: ApplicationDetail }) {
  const router = useRouter();
  const [send, busy, error, done] = useSend(app.id);
  const closed = app.status === "rejected" || app.status === "withdrawn";
  return (
    <div className="stack">
      <p>
        <Link href="/applications">← Applications</Link>
      </p>
      <div>
        <h1 style={{ marginBottom: 4 }}>{app.job_title}</h1>
        <p style={{ fontSize: "1.1rem", margin: 0 }}>{app.company_name}</p>
        <p className="small muted">
          Applied {formatDate(app.applied_on)}
          {app.location ? ` · ${app.location}` : ""}
          {app.source ? ` · ${app.source}` : ""}
        </p>
        <span className="row">
          {app.application_url ? (
            <a href={app.application_url} target="_blank" rel="noopener noreferrer nofollow">
              Original posting<span className="visually-hidden"> (opens in a new tab)</span>
            </a>
          ) : null}
          {app.job_id ? <Link href={`/jobs/${app.job_id}`}>Job on SCREED</Link> : null}
          {app.job_state ? (
            <span className={`badge ${app.job_state.state === "active" ? "" : "badge--closed"}`}>
              {JOB_STATE_LABELS[app.job_state.state]}
            </span>
          ) : null}
        </span>
      </div>

      <div aria-live="polite">
        {error ? <p className="notice notice--error">{error}</p> : null}
        {done && !error ? <p className="visually-hidden">{done}</p> : null}
      </div>

      <Section title="Status">
        <div className="row">
          <label htmlFor="detail-status">Current status</label>
          <select
            id="detail-status"
            value={app.status}
            disabled={busy}
            onChange={(e) => send("", "PATCH", { status: e.target.value })}
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {statusLabel(s)}
              </option>
            ))}
          </select>
          <span className="small muted">since {formatDateTime(app.status_changed_at)}</span>
        </div>
      </Section>

      <Section title="Follow-up">
        <form
          className="row"
          onSubmit={(e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            void send("", "PATCH", {
              next_follow_up_at: v.next_follow_up_at ? localInputToIso(v.next_follow_up_at) : null,
              follow_up_note: v.follow_up_note,
            });
          }}
        >
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="d-follow">Next follow-up</label>
            <input
              id="d-follow"
              name="next_follow_up_at"
              type="datetime-local"
              defaultValue={isoToLocalInput(app.next_follow_up_at)}
            />
          </div>
          <div className="field" style={{ flex: 1, marginBottom: 0 }}>
            <label htmlFor="d-follow-note">Reminder note</label>
            <input
              id="d-follow-note"
              name="follow_up_note"
              maxLength={200}
              defaultValue={app.follow_up_note ?? ""}
            />
          </div>
          <button className="button button--small" type="submit" disabled={busy}>
            Save follow-up
          </button>
          {app.next_follow_up_at ? (
            <button
              type="button"
              className="button button--small button--secondary"
              disabled={busy}
              onClick={() => send("", "PATCH", { next_follow_up_at: null, follow_up_note: null })}
            >
              Clear
            </button>
          ) : null}
        </form>
        <p className="small muted">
          {closed
            ? "This application is closed, so no reminders are sent."
            : app.reminders_active
              ? "You get a Telegram reminder at the follow-up time (respecting your quiet hours and pause)."
              : "Telegram reminders are not switched on for SCREED yet; follow-ups still show here and in /followups."}
        </p>
      </Section>

      <Section title="Interviews">
        {app.interviews.length === 0 ? <p className="small muted">No interviews yet.</p> : null}
        <ul className="list-plain stack">
          {app.interviews.map((i) => (
            <InterviewRow key={i.id} interview={i} send={send} busy={busy} />
          ))}
        </ul>
        <details>
          <summary>Schedule an interview</summary>
          <form
            className="stack"
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const form = e.currentTarget;
              const v = formValues(form);
              const at = v.scheduled_at ? localInputToIso(v.scheduled_at) : null;
              if (!at) return;
              const ok = await send("/interviews", "POST", {
                scheduled_at: at,
                kind: v.kind ?? "video",
                duration_minutes: v.duration_minutes ? Number(v.duration_minutes) : null,
                location: v.location,
                interviewer: v.interviewer,
                preparation: v.preparation,
                notes: v.notes,
              });
              if (ok) form.reset();
            }}
          >
            <div className="grid-2">
              <div className="field">
                <label htmlFor="i-at">Date and time *</label>
                <input id="i-at" name="scheduled_at" type="datetime-local" required />
              </div>
              <div className="field">
                <label htmlFor="i-kind">Type</label>
                <select id="i-kind" name="kind" defaultValue="video">
                  {INTERVIEW_KINDS.map((k) => (
                    <option key={k} value={k}>
                      {INTERVIEW_KIND_LABELS[k]}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="i-duration">Duration (minutes)</label>
                <input id="i-duration" name="duration_minutes" type="number" min={5} max={1440} />
              </div>
              <div className="field">
                <label htmlFor="i-location">Location or video link</label>
                <input id="i-location" name="location" maxLength={500} />
              </div>
              <div className="field">
                <label htmlFor="i-who">Interviewer</label>
                <input id="i-who" name="interviewer" maxLength={200} />
              </div>
            </div>
            <div className="field">
              <label htmlFor="i-prep">Preparation and questions</label>
              <textarea id="i-prep" name="preparation" rows={3} maxLength={20000} />
            </div>
            <div className="field">
              <label htmlFor="i-notes">Notes</label>
              <textarea id="i-notes" name="notes" rows={2} maxLength={20000} />
            </div>
            <button className="button button--small" type="submit" disabled={busy}>
              Add interview
            </button>
          </form>
        </details>
      </Section>

      <Section title="Reminders">
        {app.reminders.length === 0 ? <p className="small muted">No reminders.</p> : null}
        <ul className="list-plain stack" style={{ gap: 4 }}>
          {app.reminders.map((r) => (
            <li key={r.id} className="small row">
              <span>
                {formatDateTime(r.remind_at)} · {r.kind.replace("_", "-")} · {r.status}
                {r.note ? ` · ${r.note}` : ""}
              </span>
              {r.status === "pending" || r.status === "retrying" ? (
                <button
                  type="button"
                  className="button button--small button--secondary"
                  disabled={busy}
                  onClick={() => send(`/reminders/${r.id}`, "DELETE")}
                >
                  Cancel
                </button>
              ) : null}
            </li>
          ))}
        </ul>
        {!closed ? (
          <form
            className="row"
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const form = e.currentTarget;
              const v = formValues(form);
              const at = v.remind_at ? localInputToIso(v.remind_at) : null;
              if (!at) return;
              if (await send("/reminders", "POST", { remind_at: at, note: v.note })) form.reset();
            }}
          >
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="r-at">Custom reminder</label>
              <input id="r-at" name="remind_at" type="datetime-local" required />
            </div>
            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
              <label htmlFor="r-note">Note</label>
              <input id="r-note" name="note" maxLength={200} />
            </div>
            <button className="button button--small" type="submit" disabled={busy}>
              Add reminder
            </button>
          </form>
        ) : null}
      </Section>

      <Section title="Details and notes">
        <form
          className="stack"
          onSubmit={(e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            void send("", "PATCH", {
              company_name: v.company_name ?? app.company_name,
              job_title: v.job_title ?? app.job_title,
              application_url: v.application_url,
              location: v.location,
              source: v.source,
              applied_on: v.applied_on ?? app.applied_on,
              contact_name: v.contact_name,
              contact_email: v.contact_email,
              contact_phone: v.contact_phone,
              recruiter_name: v.recruiter_name,
              notes: v.notes,
            });
          }}
        >
          <div className="grid-2">
            {(
              [
                ["company_name", "Company", app.company_name, "text"],
                ["job_title", "Job title", app.job_title, "text"],
                ["application_url", "URL", app.application_url, "url"],
                ["applied_on", "Application date", app.applied_on, "date"],
                ["location", "Location", app.location, "text"],
                ["source", "Source", app.source, "text"],
                ["contact_name", "Contact", app.contact_name, "text"],
                ["contact_email", "Contact email", app.contact_email, "email"],
                ["contact_phone", "Contact phone", app.contact_phone, "tel"],
                ["recruiter_name", "Recruiter", app.recruiter_name, "text"],
              ] as const
            ).map(([name, label, value, type]) => (
              <div className="field" key={name}>
                <label htmlFor={`e-${name}`}>{label}</label>
                <input id={`e-${name}`} name={name} type={type} defaultValue={value ?? ""} />
              </div>
            ))}
          </div>
          <div className="field">
            <label htmlFor="e-notes">Private notes</label>
            <textarea
              id="e-notes"
              name="notes"
              rows={5}
              maxLength={20000}
              defaultValue={app.notes ?? ""}
            />
            <span className="small muted">
              Only you can see notes; they are never sent in reminders.
            </span>
          </div>
          <button className="button button--small" type="submit" disabled={busy}>
            Save details
          </button>
        </form>
      </Section>

      <Section title="History">
        <ol className="list-plain stack" style={{ gap: 4 }} aria-label="Application history">
          {app.events.map((event) => (
            <li key={event.id} className="small">
              <span className="muted">{formatDateTime(event.created_at)}</span> ·{" "}
              {EVENT_LABELS[event.kind] ?? event.kind}
              {event.kind === "status_changed"
                ? `: ${statusLabel(event.from_status ?? "")} → ${statusLabel(event.to_status ?? "")}`
                : ""}
              {Array.isArray((event.details as { fields?: unknown }).fields)
                ? ` (${(event.details as { fields: string[] }).fields.join(", ").replaceAll("_", " ")})`
                : ""}
              {" · "}
              {event.actor === "you" ? "by you" : "by SCREED"}
              {event.via !== "web" ? ` via ${event.via}` : ""}
            </li>
          ))}
        </ol>
      </Section>

      <Section title="Delete">
        <p className="small muted">
          Deletes this application with its history, interviews and reminders.
        </p>
        <button
          type="button"
          className="button button--small button--danger"
          disabled={busy}
          onClick={async () => {
            if (!window.confirm("Delete this application and its history?")) return;
            if (await send("", "DELETE")) router.push("/applications");
          }}
        >
          Delete application
        </button>
      </Section>
    </div>
  );
}
