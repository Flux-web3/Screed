"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";

import type { ApplicationDetail, InterviewOut } from "@/lib/api/types";
import {
  INTERVIEW_KINDS,
  INTERVIEW_KIND_LABELS,
  JOB_STATE_LABELS,
  STATUSES,
  SUBMISSION_CHANNELS,
  dayToIso,
  eventLabel,
  isClosed,
  isUnsent,
  isoToLocalInput,
  localInputToIso,
  statusLabel,
} from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";
import { formatDate, humanize } from "@/lib/format";

import { SubmissionFields } from "./ApplicationForm";
import { monogram } from "./JobCard";
import { StageTrack } from "./StageTrack";
import { DateLeaf, Day, When } from "./When";

const VIA_LABELS: Record<string, string> = { miniapp: "the Mini App", telegram: "the bot" };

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
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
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

/** The interview form's values as the API takes them. */
function interviewBody(form: HTMLFormElement) {
  const v = formValues(form);
  return {
    scheduled_at: v.scheduled_at ? localInputToIso(v.scheduled_at) : null,
    kind: v.kind ?? "video",
    duration_minutes: v.duration_minutes ? Number(v.duration_minutes) : null,
    location: v.location,
    interviewer: v.interviewer,
    preparation: v.preparation,
    notes: v.notes,
  };
}

/** Fields shared by scheduling an interview and changing one. */
function InterviewFields({ id, interview }: { id: string; interview?: InterviewOut }) {
  return (
    <>
      <div className="grid-2">
        <div className="field">
          <label htmlFor={`${id}-at`}>Date and time *</label>
          <input
            id={`${id}-at`}
            name="scheduled_at"
            type="datetime-local"
            required
            defaultValue={isoToLocalInput(interview?.scheduled_at)}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-kind`}>Type</label>
          <select id={`${id}-kind`} name="kind" defaultValue={interview?.kind ?? "video"}>
            {INTERVIEW_KINDS.map((k) => (
              <option key={k} value={k}>
                {INTERVIEW_KIND_LABELS[k]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-duration`}>Duration (minutes)</label>
          <input
            id={`${id}-duration`}
            name="duration_minutes"
            type="number"
            min={5}
            max={1440}
            defaultValue={interview?.duration_minutes ?? ""}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-location`}>Location or video link</label>
          <input
            id={`${id}-location`}
            name="location"
            maxLength={500}
            defaultValue={interview?.location ?? ""}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-who`}>Interviewer</label>
          <input
            id={`${id}-who`}
            name="interviewer"
            maxLength={200}
            defaultValue={interview?.interviewer ?? ""}
          />
        </div>
      </div>
      <div className="field">
        <label htmlFor={`${id}-prep`}>Preparation and questions</label>
        <textarea
          id={`${id}-prep`}
          name="preparation"
          rows={3}
          maxLength={20000}
          defaultValue={interview?.preparation ?? ""}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-notes`}>Notes</label>
        <textarea
          id={`${id}-notes`}
          name="notes"
          rows={2}
          maxLength={20000}
          defaultValue={interview?.notes ?? ""}
        />
      </div>
    </>
  );
}

/** Change or reschedule one interview; also the place for notes afterwards. */
function InterviewEdit({
  interview,
  send,
  busy,
}: {
  interview: InterviewOut;
  send: Send;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        {interview.status === "scheduled" ? "Reschedule or edit" : "Edit or add notes"}
      </summary>
      {open ? (
        <form
          className="form"
          aria-label="Edit interview"
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const { scheduled_at, ...rest } = interviewBody(e.currentTarget);
            if (!scheduled_at) return;
            // The field holds whole minutes: send the time only when it was changed,
            // because a new time also means a new reminder.
            const moved = isoToLocalInput(scheduled_at) !== isoToLocalInput(interview.scheduled_at);
            const body = moved ? { scheduled_at, ...rest } : rest;
            if (await send(`/interviews/${interview.id}`, "PATCH", body)) setOpen(false);
          }}
        >
          <InterviewFields id={`i-${interview.id}`} interview={interview} />
          <button className="button button--small" type="submit" disabled={busy}>
            Save interview
          </button>
        </form>
      ) : null}
    </details>
  );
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
    <li className="with-when with-when--top">
      <DateLeaf iso={interview.scheduled_at} />
      <div className="stack stack--tight">
        <div>
          <strong>
            {INTERVIEW_KIND_LABELS[interview.kind] ?? interview.kind},{" "}
            <When iso={interview.scheduled_at} />
          </strong>
          <p className="small muted">
            {[
              humanize(interview.status),
              interview.duration_minutes ? `${interview.duration_minutes} min` : null,
              interview.interviewer ? `with ${interview.interviewer}` : null,
            ]
              .filter(Boolean)
              .join(", ")}
          </p>
        </div>
        {interview.location ? <span className="small">Where: {interview.location}</span> : null}
        {interview.preparation ? (
          <span className="small description">Preparation: {interview.preparation}</span>
        ) : null}
        {interview.notes ? (
          <span className="small description">Notes: {interview.notes}</span>
        ) : null}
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
        {interview.status !== "cancelled" ? (
          <InterviewEdit interview={interview} send={send} busy={busy} />
        ) : null}
      </div>
    </li>
  );
}

/** Say how the due follow-up ended. SCREED records it; it contacts nobody. */
function FollowUpActions({ send, busy }: { send: Send; busy: boolean }) {
  return (
    <form
      className="row row--end"
      aria-label="Record this follow-up"
      onSubmit={(e: FormEvent<HTMLFormElement>) => {
        e.preventDefault();
        const channel = formValues(e.currentTarget).channel;
        void send("/follow-up", "POST", { outcome: "sent", channel });
      }}
    >
      <div className="field">
        <label htmlFor="n-channel">How you followed up</label>
        <select id="n-channel" name="channel" defaultValue="email">
          <option value="email">Email</option>
          <option value="phone">Phone</option>
          <option value="message">Message</option>
          <option value="in_person">In person</option>
          <option value="other">Other</option>
        </select>
      </div>
      <button className="button button--small" type="submit" disabled={busy}>
        I followed up
      </button>
      <button
        type="button"
        className="button button--small button--secondary"
        disabled={busy}
        onClick={() => send("/follow-up", "POST", { outcome: "dismissed" })}
      >
        Not needed
      </button>
    </form>
  );
}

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
  const nextAt = app.next_interview_at ? new Date(app.next_interview_at).getTime() : null;
  const interview = app.interviews.find(
    (i) => i.status === "scheduled" && new Date(i.scheduled_at).getTime() === nextAt,
  );
  return (
    <section className="next next--slim" aria-labelledby="app-next">
      <h2 id="app-next">What is next</h2>
      {interview ? (
        <p>
          <b>
            {INTERVIEW_KIND_LABELS[interview.kind] ?? interview.kind} interview,{" "}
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
      {unsent ? <MarkApplied send={send} busy={busy} /> : null}
      {app.next_follow_up_at && !unsent ? <FollowUpActions send={send} busy={busy} /> : null}
      {!interview && !app.next_follow_up_at && !unsent ? (
        <p className="muted">
          Nothing is scheduled. Set a follow-up date below so this application does not go quiet.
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
            <Section title="Interviews">
              {app.interviews.length === 0 ? (
                <p className="small muted">No interviews yet.</p>
              ) : null}
              <ul className="rows">
                {app.interviews.map((i) => (
                  <InterviewRow key={i.id} interview={i} send={send} busy={busy} />
                ))}
              </ul>
              <details>
                <summary>Schedule an interview</summary>
                <form
                  className="form"
                  onSubmit={async (e: FormEvent<HTMLFormElement>) => {
                    e.preventDefault();
                    const form = e.currentTarget;
                    const body = interviewBody(form);
                    if (!body.scheduled_at) return;
                    const ok = await send("/interviews", "POST", body);
                    if (ok) form.reset();
                  }}
                >
                  <InterviewFields id="i" />
                  <button className="button button--small" type="submit" disabled={busy}>
                    Add interview
                  </button>
                </form>
              </details>
            </Section>

            <Section title="Follow-up">
              <form
                key={`${app.next_follow_up_at}|${app.follow_up_note}`}
                className="row row--end"
                onSubmit={(e: FormEvent<HTMLFormElement>) => {
                  e.preventDefault();
                  const v = formValues(e.currentTarget);
                  void send("", "PATCH", {
                    next_follow_up_at: v.next_follow_up_at
                      ? localInputToIso(v.next_follow_up_at)
                      : null,
                    follow_up_note: v.follow_up_note,
                  });
                }}
              >
                <div className="field">
                  <label htmlFor="d-follow">Next follow-up</label>
                  <input
                    id="d-follow"
                    name="next_follow_up_at"
                    type="datetime-local"
                    defaultValue={isoToLocalInput(app.next_follow_up_at)}
                  />
                </div>
                <div className="field grow">
                  <label htmlFor="d-follow-note">Reminder note</label>
                  <input
                    id="d-follow-note"
                    name="follow_up_note"
                    maxLength={200}
                    defaultValue={app.follow_up_note ?? ""}
                  />
                </div>
                <button className="button button--secondary" type="submit" disabled={busy}>
                  Save follow-up
                </button>
                {app.next_follow_up_at ? (
                  <button
                    type="button"
                    className="button button--small button--secondary"
                    disabled={busy}
                    onClick={() =>
                      send("", "PATCH", { next_follow_up_at: null, follow_up_note: null })
                    }
                  >
                    Clear
                  </button>
                ) : null}
              </form>
              <p className="small muted">
                {closed
                  ? `This application is ${archived ? "archived" : "closed"}, so no reminders are sent.`
                  : app.reminders_active
                    ? "You get a Telegram reminder at the follow-up time (respecting your quiet hours and pause)."
                    : "Telegram reminders are not switched on for SCREED yet; follow-ups still show here and in /followups."}
              </p>
            </Section>

            <Section title="Reminders">
              {app.reminders.length === 0 ? <p className="small muted">No reminders.</p> : null}
              <ul className="rows small">
                {app.reminders.map((r) => (
                  <li key={r.id} className="item">
                    <span className="item__main">
                      <When iso={r.remind_at} />
                      <span className="muted">
                        {[humanize(r.kind), r.status, r.note].filter(Boolean).join(", ")}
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
                    contact_name: v.contact_name,
                    contact_email: v.contact_email,
                    contact_phone: v.contact_phone,
                    recruiter_name: v.recruiter_name,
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
                  <summary>Job and contact details</summary>
                  <div className="grid-2">
                    {(
                      [
                        ["company_name", "Company", app.company_name, "text"],
                        ["job_title", "Job title", app.job_title, "text"],
                        ["application_url", "URL", app.application_url, "url"],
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
          <Section title="History">
            <ol className="timeline" aria-label="Application history">
              {app.events.map((event) => (
                <li key={event.id}>
                  <div>
                    {eventLabel(event)}
                    {event.kind === "status_changed"
                      ? `: ${statusLabel(event.from_status ?? "")} → ${statusLabel(event.to_status ?? "")}`
                      : ""}
                    {Array.isArray((event.details as { fields?: unknown }).fields)
                      ? ` (${(event.details as { fields: string[] }).fields.join(", ").replaceAll("_", " ")})`
                      : ""}
                  </div>
                  {event.note ? <p className="description">{event.note}</p> : null}
                  <div className="muted">
                    {event.occurred_at !== event.created_at ? (
                      <>
                        On <Day iso={event.occurred_at} />, recorded{" "}
                      </>
                    ) : null}
                    <When iso={event.created_at} mid={event.occurred_at !== event.created_at} />,{" "}
                    {event.actor === "you" ? "by you" : "by SCREED"}
                    {event.via !== "web" ? ` via ${VIA_LABELS[event.via] ?? event.via}` : ""}
                  </div>
                </li>
              ))}
            </ol>
          </Section>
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
