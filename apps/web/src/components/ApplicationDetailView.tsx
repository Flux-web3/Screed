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
import { formatDate, humanize } from "@/lib/format";

import { ContactsSection, OfferSection } from "./ApplicationDetails";
import { Fold } from "./Fold";
import { monogram } from "./JobCard";
import { StageTrack } from "./StageTrack";
import { DateLeaf, When } from "./When";

export type Send = (path: string, method: string, body?: unknown) => Promise<boolean>;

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

export function Section({
  title,
  hint,
  children,
  open = false,
}: {
  title: string;
  hint?: ReactNode;
  children: ReactNode;
  /** Always in view, also on a phone. */
  open?: boolean;
}) {
  return (
    <section className="panel" aria-label={title}>
      {open ? (
        <>
          <h2>{title}</h2>
          {children}
        </>
      ) : (
        <Fold title={title} hint={hint}>
          {children}
        </Fold>
      )}
    </section>
  );
}

export function formValues(form: HTMLFormElement): Record<string, string | null> {
  const out: Record<string, string | null> = {};
  new FormData(form).forEach((value, key) => {
    const v = String(value).trim();
    out[key] = v === "" ? null : v;
  });
  return out;
}

/** The fields of one interview, for a new one or to correct one. */
function InterviewFields({ of }: { of?: InterviewOut }) {
  const id = (name: string) => (of ? `i-${name}-${of.id}` : `i-${name}`);
  return (
    <>
      <div className="grid-2">
        <div className="field">
          <label htmlFor={id("at")}>Date and time *</label>
          <input
            id={id("at")}
            name="scheduled_at"
            type="datetime-local"
            required
            defaultValue={isoToLocalInput(of?.scheduled_at)}
          />
        </div>
        <div className="field">
          <label htmlFor={id("kind")}>Type</label>
          <select id={id("kind")} name="kind" defaultValue={of?.kind ?? "video"}>
            {INTERVIEW_KINDS.map((k) => (
              <option key={k} value={k}>
                {INTERVIEW_KIND_LABELS[k]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={id("duration")}>Duration (minutes)</label>
          <input
            id={id("duration")}
            name="duration_minutes"
            type="number"
            min={5}
            max={1440}
            defaultValue={of?.duration_minutes ?? ""}
          />
        </div>
        <div className="field">
          <label htmlFor={id("location")}>Location or video link</label>
          <input
            id={id("location")}
            name="location"
            maxLength={500}
            defaultValue={of?.location ?? ""}
          />
        </div>
        <div className="field">
          <label htmlFor={id("who")}>Interviewer</label>
          <input
            id={id("who")}
            name="interviewer"
            maxLength={200}
            defaultValue={of?.interviewer ?? ""}
          />
        </div>
      </div>
      <div className="field">
        <label htmlFor={id("prep")}>Preparation and questions</label>
        <textarea
          id={id("prep")}
          name="preparation"
          rows={3}
          maxLength={20000}
          defaultValue={of?.preparation ?? ""}
        />
      </div>
      <div className="field">
        <label htmlFor={id("notes")}>Notes</label>
        <textarea
          id={id("notes")}
          name="notes"
          rows={2}
          maxLength={20000}
          defaultValue={of?.notes ?? ""}
        />
      </div>
    </>
  );
}

/** What the fields hold, or null without a date. `before` keeps its seconds when the time
    was not touched, so that saving a note does not count as moving the interview. */
function interviewValues(form: HTMLFormElement, before?: InterviewOut) {
  const v = formValues(form);
  const at = v.scheduled_at ? localInputToIso(v.scheduled_at) : null;
  if (!at) return null;
  const same = before && v.scheduled_at === isoToLocalInput(before.scheduled_at);
  return {
    scheduled_at: same ? before.scheduled_at : at,
    kind: v.kind ?? "video",
    duration_minutes: v.duration_minutes ? Number(v.duration_minutes) : null,
    location: v.location,
    interviewer: v.interviewer,
    preparation: v.preparation,
    notes: v.notes,
  };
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
        ) : (
          <span className="row">
            <button
              type="button"
              className="button button--small button--secondary"
              disabled={busy}
              onClick={() => send(`/interviews/${interview.id}`, "PATCH", { status: "scheduled" })}
            >
              Mark as scheduled again
            </button>
          </span>
        )}
        <details>
          <summary>Change this interview</summary>
          <form
            className="form"
            // A saved change draws the fields again with what is stored now.
            key={interview.updated_at}
            onSubmit={(e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const values = interviewValues(e.currentTarget, interview);
              if (values) void send(`/interviews/${interview.id}`, "PATCH", values);
            }}
          >
            <InterviewFields of={interview} />
            <button className="button button--small" type="submit" disabled={busy}>
              Save changes
            </button>
          </form>
        </details>
      </div>
    </li>
  );
}

/** What is due on this application, before anything there is to fill in. */
function NextUp({ app, closed }: { app: ApplicationDetail; closed: boolean }) {
  if (closed) return null;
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
            Follow up <When mid iso={app.next_follow_up_at} />
          </b>
          {app.follow_up_note ? <span className="muted">: {app.follow_up_note}</span> : null}
        </p>
      ) : null}
      {!interview && !app.next_follow_up_at ? (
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
  const closed =
    app.status === "rejected" || app.status === "withdrawn" || app.archived_at !== null;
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
                `${app.sent ? "Applied" : "Opened"} ${formatDate(app.applied_on)}`,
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
              disabled={busy}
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
        </section>
      </header>

      {app.archived_at ? (
        <div className="notice row">
          <p>
            Archived <When mid iso={app.archived_at} />. It is off your board and calendar and sends
            no reminders; its stage and history stay.
          </p>
          <button
            type="button"
            className="button button--small button--secondary"
            disabled={busy}
            onClick={() => send("", "PATCH", { archived: false })}
          >
            Take out of the archive
          </button>
        </div>
      ) : null}

      <div aria-live="polite">
        {error ? <p className="notice notice--error">{error}</p> : null}
        {done && !error ? <p className="visually-hidden">{done}</p> : null}
      </div>

      <div className="split">
        <div className="stack stack--loose">
          <NextUp app={app} closed={closed} />
          <Section title="Interviews" open>
            {app.interviews.length === 0 ? <p className="small muted">No interviews yet.</p> : null}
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
                  const values = interviewValues(form);
                  if (values && (await send("/interviews", "POST", values))) form.reset();
                }}
              >
                <InterviewFields />
                <button className="button button--small" type="submit" disabled={busy}>
                  Add interview
                </button>
              </form>
            </details>
          </Section>

          <OfferSection
            // A saved change draws the fields again with what is stored now.
            key={JSON.stringify(app.offer)}
            offer={app.offer ?? null}
            stage={app.status}
            send={send}
            busy={busy}
          />

          <Section
            title="Follow-up"
            hint={app.next_follow_up_at ? <When mid iso={app.next_follow_up_at} /> : "None set"}
          >
            <form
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
                ? "This application is closed or archived, so no reminders are sent."
                : app.reminders_active
                  ? "You get a Telegram reminder at the follow-up time (respecting your quiet hours and pause)."
                  : "Telegram reminders are not switched on for SCREED yet; follow-ups still show here and in /followups."}
            </p>
          </Section>

          <Section title="Reminders" hint={app.reminders.length || "None"}>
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

          <ContactsSection contacts={app.contacts} send={send} busy={busy} />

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
                  applied_on: v.applied_on ?? app.applied_on,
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
              </details>
              <button className="button" type="submit" disabled={busy}>
                Save details
              </button>
            </form>
          </Section>
        </div>
        <div className="stack stack--loose">
          {children}
          <Section title="History">
            <ol className="timeline" aria-label="Application history">
              {app.events.map((event) => (
                <li key={event.id}>
                  <div>
                    {EVENT_LABELS[event.kind] ?? event.kind}
                    {event.kind === "archived" && event.actor !== "you"
                      ? ": opened 30 days ago or more and not touched since"
                      : ""}
                    {event.kind === "status_changed"
                      ? `: ${statusLabel(event.from_status ?? "")} → ${statusLabel(event.to_status ?? "")}`
                      : ""}
                    {Array.isArray((event.details as { fields?: unknown }).fields)
                      ? ` (${(event.details as { fields: string[] }).fields.join(", ").replaceAll("_", " ")})`
                      : ""}
                  </div>
                  <div className="muted">
                    <When iso={event.created_at} />,{" "}
                    {event.actor === "you" ? "by you" : "by SCREED"}
                    {event.via !== "web" ? ` via ${event.via}` : ""}
                  </div>
                </li>
              ))}
            </ol>
          </Section>
          <Section title="Archive or delete">
            {app.archived_at ? null : (
              <>
                <p className="small muted">
                  Archiving takes it off your board and stops its reminders. Nothing is lost, and
                  you can take it back out.
                </p>
                <button
                  type="button"
                  className="button button--small button--secondary"
                  disabled={busy}
                  onClick={() => send("", "PATCH", { archived: true })}
                >
                  Archive application
                </button>
              </>
            )}
            <p className="small muted">
              Deleting removes this application with its history, interviews, contacts, offer and
              reminders. This cannot be undone.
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
