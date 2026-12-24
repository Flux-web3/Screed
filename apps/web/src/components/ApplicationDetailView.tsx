"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";

import type { ApplicationDetail } from "@/lib/api/types";
import {
  INTERVIEW_KIND_LABELS,
  JOB_STATE_LABELS,
  REMINDER_LABELS,
  STATUSES,
  SUBMISSION_CHANNELS,
  dayToIso,
  isClosed,
  isUnsent,
  localInputToIso,
  statusLabel,
} from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";
import { deliveryLabel, formatDate, humanize } from "@/lib/format";

import { ApplicationContacts } from "./ApplicationContacts";
import { SubmissionFields } from "./ApplicationForm";
import { ApplicationFollowUp, FollowUpActions } from "./ApplicationFollowUp";
import { ApplicationHistory } from "./ApplicationHistory";
import { ApplicationInterviews } from "./ApplicationInterviews";
import { ApplicationOffer } from "./ApplicationOffer";
import { ApplicationVacancy } from "./ApplicationVacancy";
import { Section, formValues, useSend, type Send } from "./application-kit";
import { monogram } from "./JobCard";
import { StageTrack } from "./StageTrack";
import { When } from "./When";

/** The user says they applied: when, how, and the reference they were given. */
function MarkApplied({ send, busy }: { send: Send; busy: boolean }) {
  return (
    <form
      className="form"
      aria-label="Record that you applied"
      onSubmit={(e: FormEvent<HTMLFormElement>) => {
        e.preventDefault();
        const { applied_on, submission_channel, confirmation_reference } = formValues(
          e.currentTarget,
        );
        void send("", "PATCH", {
          status: "applied",
          applied_on: applied_on ?? undefined,
          submission_channel,
          confirmation_reference,
        });
      }}
    >
      <p className="small muted">
        SCREED does not apply for you. Once you have sent your application, record it here.
      </p>
      <div className="grid-2">
        <div className="field">
          <label htmlFor="m-date">Date you applied</label>
          <input id="m-date" name="applied_on" type="date" aria-describedby="m-date-hint" />
          <span className="hint" id="m-date-hint">
            Today if you leave it empty
          </span>
        </div>
        <SubmissionFields id="m" />
      </div>
      <button className="button button--small" type="submit" disabled={busy}>
        I applied
      </button>
    </form>
  );
}

/** A status change with what happened and when, kept in the history. */
function StatusNote({ app, send, busy }: { app: ApplicationDetail; send: Send; busy: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Change it with a note or an earlier date</summary>
      {open ? (
        <form
          className="form"
          aria-label="Change status"
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            const ok = await send("", "PATCH", {
              status: v.status,
              status_note: v.status_note,
              occurred_at: dayToIso(v.day),
            });
            if (ok) setOpen(false);
          }}
        >
          <div className="grid-2">
            <div className="field">
              <label htmlFor="s-status">New status</label>
              <select id="s-status" name="status">
                {STATUSES.filter((s) => s !== app.status).map((s) => (
                  <option key={s} value={s}>
                    {statusLabel(s)}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="s-day">Day it happened</label>
              <input id="s-day" name="day" type="date" aria-describedby="s-day-hint" />
              <span className="hint" id="s-day-hint">
                Today if you leave it empty
              </span>
            </div>
          </div>
          <div className="field">
            <label htmlFor="s-note">Note about this change</label>
            <textarea id="s-note" name="status_note" rows={2} maxLength={500} />
            <span className="hint">Only you can see it. It is never sent in a reminder.</span>
          </div>
          <button className="button button--small" type="submit" disabled={busy}>
            Save change
          </button>
        </form>
      ) : null}
    </details>
  );
}

/** What can be done with a closed or archived application. */
function Finished({
  app,
  send,
  busy,
  onError,
}: {
  app: ApplicationDetail;
  send: Send;
  busy: boolean;
  onError: (message: string) => void;
}) {
  const router = useRouter();
  const [starting, setStarting] = useState(false);
  const archived = app.archived_at !== null;
  const openAttempt = app.other_attempts.find((a) => !a.archived_at && !isClosed(a.status));
  return (
    <section className="next next--slim" aria-labelledby="app-over">
      <h2 id="app-over">
        {archived ? "This application is archived" : "This application is closed"}
      </h2>
      <p className="muted">
        {archived
          ? "It keeps its history and is out of your pipeline. Restore it to change it."
          : "Its history stays here. Archive it to take it out of your pipeline."}
      </p>
      <span className="row">
        <button
          type="button"
          className="button button--small button--secondary"
          disabled={busy}
          onClick={() => send(archived ? "/restore" : "/archive", "POST")}
        >
          {archived ? "Restore" : "Archive"}
        </button>
        {openAttempt ? (
          <Link href={`/applications/${openAttempt.id}`}>Open your current attempt</Link>
        ) : app.job_id ? (
          <button
            type="button"
            className="button button--small"
            disabled={busy || starting}
            onClick={async () => {
              setStarting(true);
              try {
                const created = await api<ApplicationDetail>("me/applications", {
                  method: "POST",
                  body: { job_id: app.job_id, status: "preparing", confirm_distinct: true },
                });
                router.push(`/applications/${created.id}`);
              } catch (caught) {
                onError(errorMessage(caught));
                setStarting(false);
              }
            }}
          >
            Apply again
          </button>
        ) : null}
      </span>
    </section>
  );
}

/** What is due on this application, before anything there is to fill in. */
function NextUp({ app, send, busy }: { app: ApplicationDetail; send: Send; busy: boolean }) {
  const unsent = isUnsent(app.status);
  const suggestion = app.follow_up.state === "suggested" ? app.follow_up.suggestion : null;
  const nextAt = app.next_interview_at ? new Date(app.next_interview_at).getTime() : null;
  const interview = app.interviews.find(
    (i) => i.status === "scheduled" && new Date(i.scheduled_at).getTime() === nextAt,
  );
  const answering = app.offer && ["open", "negotiating"].includes(app.offer.status);
  return (
    <section className="next next--slim" aria-labelledby="app-next">
      <h2 id="app-next">What is next</h2>
      {interview ? (
        <p>
          <b>
            {INTERVIEW_KIND_LABELS[interview.kind] ?? interview.kind}
            {interview.kind === "assessment" ? "" : " interview"},{" "}
            <When mid iso={interview.scheduled_at} />
          </b>
        </p>
      ) : null}
      {app.next_follow_up_at ? (
        <p>
          <b>
            {unsent ? "Reminder" : "Follow up"} <When mid iso={app.next_follow_up_at} />
          </b>
          {app.follow_up_note ? <span className="muted">: {app.follow_up_note}</span> : null}
        </p>
      ) : null}
      {unsent && app.deadline_on ? (
        <p>
          <b>Last day to apply: {formatDate(app.deadline_on)}</b>
        </p>
      ) : null}
      {unsent ? <MarkApplied send={send} busy={busy} /> : null}
      {app.next_follow_up_at && !unsent ? <FollowUpActions send={send} busy={busy} /> : null}
      {app.offer && answering ? (
        <p>
          <b>
            {app.offer.respond_by
              ? `Answer the offer by ${formatDate(app.offer.respond_by)}`
              : "Answer the offer"}
          </b>
        </p>
      ) : null}
      {!interview && !app.next_follow_up_at && !unsent && !answering ? (
        <p className="muted">
          Nothing is scheduled.{" "}
          {suggestion ? (
            <>
              {suggestion.due
                ? "SCREED suggests following up now."
                : `SCREED suggests following up on ${formatDate(suggestion.on)}.`}{" "}
              <a href="#follow-up">See why</a>
            </>
          ) : (
            app.follow_up.message
          )}
        </p>
      ) : null}
    </section>
  );
}

export function ApplicationDetailView({
  app,
  children,
}: {
  app: ApplicationDetail;
  /** Preparation, documents and materials: the supporting column. */
  children?: ReactNode;
}) {
  const router = useRouter();
  const [send, busy, error, done] = useSend(app.id);
  const [failed, setFailed] = useState<string | null>(null);
  const archived = app.archived_at !== null;
  const closed = isClosed(app.status) || archived;
  const sentBy = app.submission_channel ? SUBMISSION_CHANNELS[app.submission_channel] : null;
  return (
    <div className="stack">
      <header className="job-hero">
        <p className="crumbs">
          <Link href="/applications">Applications</Link>
        </p>
        <div className="job-hero__title">
          <span className="monogram" aria-hidden="true">
            {monogram(app.company_name)}
          </span>
          <div className="stack stack--tight">
            <h1>{app.job_title}</h1>
            <p>{app.company_name}</p>
            <p className="small muted">
              {[
                app.applied_on ? `Applied ${formatDate(app.applied_on)}` : "Not sent",
                sentBy?.toLowerCase(),
                app.confirmation_reference && `reference ${app.confirmation_reference}`,
                app.location,
                app.source && `via ${app.source}`,
              ]
                .filter(Boolean)
                .join(", ")}
            </p>
            <div className="row small">
              {app.application_url ? (
                <a href={app.application_url} target="_blank" rel="noopener noreferrer nofollow">
                  Original posting<span className="visually-hidden"> (opens in a new tab)</span>
                </a>
              ) : null}
              {app.job_id ? <Link href={`/jobs/${app.job_id}`}>Job on SCREED</Link> : null}
              {app.job_state ? (
                <span
                  className={`badge ${app.job_state.state === "active" ? "badge--strong" : "badge--closed"}`}
                >
                  {JOB_STATE_LABELS[app.job_state.state]}
                </span>
              ) : null}
            </div>
          </div>
        </div>
        <section className="app-status" aria-label="Status">
          <StageTrack
            status={app.status}
            reached={app.events.flatMap((e) =>
              [e.from_status, e.to_status].filter((v) => v != null),
            )}
          />
          <div className="row status-row">
            <label htmlFor="detail-status">Current status</label>
            <select
              id="detail-status"
              value={app.status}
              disabled={busy || archived}
              onChange={(e) => send("", "PATCH", { status: e.target.value })}
            >
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {statusLabel(s)}
                </option>
              ))}
            </select>
            <span className="small muted">
              since <When mid iso={app.status_changed_at} />
            </span>
          </div>
          {archived ? null : <StatusNote key={app.status} app={app} send={send} busy={busy} />}
        </section>
      </header>

      <div aria-live="polite">
        {(error ?? failed) ? <p className="notice notice--error">{error ?? failed}</p> : null}
        {done && !error ? <p className="visually-hidden">{done}</p> : null}
      </div>

      <div className="split">
        <div className="stack stack--loose">
          {closed ? (
            <Finished app={app} send={send} busy={busy} onError={setFailed} />
          ) : (
            <NextUp app={app} send={send} busy={busy} />
          )}
          <fieldset className="stack stack--loose" disabled={archived}>
            <ApplicationInterviews app={app} send={send} busy={busy} />

            <ApplicationOffer app={app} send={send} busy={busy} />

            <ApplicationContacts app={app} send={send} busy={busy} />

            <ApplicationFollowUp app={app} send={send} busy={busy} />

            <Section title="Reminders">
              {app.reminders.length === 0 ? <p className="small muted">No reminders.</p> : null}
              <ul className="rows small">
                {app.reminders.map((r) => (
                  <li key={r.id} className="item">
                    <span className="item__main">
                      <When iso={r.remind_at} />
                      <span className="muted">
                        {[
                          REMINDER_LABELS[r.kind] ?? humanize(r.kind),
                          r.undelivered && r.status_reason !== "delivery_unknown"
                            ? "not delivered"
                            : deliveryLabel(r.status, r.status_reason),
                          r.note,
                        ]
                          .filter(Boolean)
                          .join(", ")}
                      </span>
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
                    ) : r.undelivered && !closed ? (
                      <button
                        type="button"
                        className="button button--small button--secondary"
                        disabled={busy}
                        onClick={() => send(`/reminders/${r.id}/retry`, "POST")}
                      >
                        Send again
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
              {!closed ? (
                <details>
                  <summary>Set a custom reminder</summary>
                  <form
                    className="row row--end"
                    onSubmit={async (e: FormEvent<HTMLFormElement>) => {
                      e.preventDefault();
                      const form = e.currentTarget;
                      const v = formValues(form);
                      const at = v.remind_at ? localInputToIso(v.remind_at) : null;
                      if (!at) return;
                      if (await send("/reminders", "POST", { remind_at: at, note: v.note }))
                        form.reset();
                    }}
                  >
                    <div className="field">
                      <label htmlFor="r-at">Remind me at</label>
                      <input id="r-at" name="remind_at" type="datetime-local" required />
                    </div>
                    <div className="field grow">
                      <label htmlFor="r-note">Note</label>
                      <input id="r-note" name="note" maxLength={200} />
                    </div>
                    <button className="button button--secondary" type="submit" disabled={busy}>
                      Add reminder
                    </button>
                  </form>
                </details>
              ) : null}
            </Section>

            <ApplicationVacancy app={app} send={send} busy={busy} />

            <Section title="Details and notes">
              <form
                className="form"
                onSubmit={(e: FormEvent<HTMLFormElement>) => {
                  e.preventDefault();
                  const v = formValues(e.currentTarget);
                  void send("", "PATCH", {
                    company_name: v.company_name ?? app.company_name,
                    job_title: v.job_title ?? app.job_title,
                    application_url: v.application_url,
                    location: v.location,
                    source: v.source,
                    // Only there once it was sent.
                    ...(app.applied_on
                      ? {
                          applied_on: v.applied_on ?? app.applied_on,
                          submission_channel: v.submission_channel,
                          confirmation_reference: v.confirmation_reference,
                        }
                      : {}),
                    deadline_on: v.deadline_on,
                    notes: v.notes,
                  });
                }}
              >
                <div className="field">
                  <label htmlFor="e-notes">Private notes</label>
                  <textarea
                    id="e-notes"
                    name="notes"
                    rows={5}
                    maxLength={20000}
                    defaultValue={app.notes ?? ""}
                  />
                  <span className="hint">
                    Only you can see notes; they are never sent in reminders.
                  </span>
                </div>
                <details>
                  <summary>Job and application details</summary>
                  <div className="grid-2">
                    {(
                      [
                        ["company_name", "Company", app.company_name, "text"],
                        ["job_title", "Job title", app.job_title, "text"],
                        ["application_url", "URL", app.application_url, "url"],
                        ["location", "Location", app.location, "text"],
                        ["source", "Source", app.source, "text"],
                        ["deadline_on", "Last day to apply", app.deadline_on, "date"],
                      ] as const
                    ).map(([name, label, value, type]) => (
                      <div className="field" key={name}>
                        <label htmlFor={`e-${name}`}>{label}</label>
                        <input
                          id={`e-${name}`}
                          name={name}
                          type={type}
                          defaultValue={value ?? ""}
                        />
                      </div>
                    ))}
                    {app.applied_on ? (
                      <>
                        <div className="field">
                          <label htmlFor="e-applied_on">Application date</label>
                          <input
                            id="e-applied_on"
                            name="applied_on"
                            type="date"
                            defaultValue={app.applied_on}
                          />
                        </div>
                        <SubmissionFields
                          id="e"
                          channel={app.submission_channel}
                          reference={app.confirmation_reference}
                        />
                      </>
                    ) : null}
                  </div>
                </details>
                <button className="button" type="submit" disabled={busy}>
                  Save details
                </button>
              </form>
            </Section>
          </fieldset>
        </div>
        <div className="stack stack--loose">
          {app.other_attempts.length ? (
            <Section title="Other attempts at this job">
              <ul className="rows small">
                {app.other_attempts.map((attempt) => (
                  <li key={attempt.id}>
                    <Link href={`/applications/${attempt.id}`}>
                      {statusLabel(attempt.status)}
                      {attempt.archived_at ? " (archived)" : ""}
                      {attempt.applied_on
                        ? `, applied ${formatDate(attempt.applied_on)}`
                        : ", not sent"}
                    </Link>
                  </li>
                ))}
              </ul>
            </Section>
          ) : null}
          {children}
          <ApplicationHistory app={app} send={send} busy={busy} />
          <Section title={closed ? "Delete" : "Archive or delete"}>
            {closed ? null : (
              <>
                <p className="small muted">
                  Archiving takes it out of your pipeline and stops its reminders. Nothing is lost.
                </p>
                <button
                  type="button"
                  className="button button--small button--secondary"
                  disabled={busy}
                  onClick={() => send("/archive", "POST")}
                >
                  Archive
                </button>
              </>
            )}
            <p className="small muted">
              Deleting removes this application with its history, interviews and reminders.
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
      </div>
    </div>
  );
}
