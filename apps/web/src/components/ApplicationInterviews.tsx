"use client";
/** Interview rounds of one application: schedule, move, cancel, and look back. */
import { useState, type FormEvent } from "react";

import type { ApplicationDetail, InterviewOut } from "@/lib/api/types";
import {
  INTERVIEW_KINDS,
  INTERVIEW_KIND_LABELS,
  isTimeZone,
  isoToZonedInput,
  zonedInputToIso,
} from "@/lib/applications";
import { humanize } from "@/lib/format";

import { ContactChoice, contactName } from "./ApplicationContacts";
import { Reveal, Section, formValues, type Send } from "./application-kit";
import { DateLeaf, InZone, When, useNow } from "./When";

type Row = { app: ApplicationDetail; interview: InterviewOut; send: Send; busy: boolean };

const RATINGS = ["Badly", "Not so well", "Neither well nor badly", "Well", "Very well"];

/** The interview form's values as the API takes them, or what is wrong with them. */
function interviewBody(form: HTMLFormElement) {
  const v = formValues(form);
  if (v.timezone && !isTimeZone(v.timezone))
    return { problem: `“${v.timezone}” is not a time zone. Use a name such as Europe/London.` };
  const at = v.scheduled_at ? zonedInputToIso(v.scheduled_at, v.timezone ?? null) : null;
  if (!at) return { problem: "Enter the date and time." };
  return {
    body: {
      scheduled_at: at,
      timezone: v.timezone,
      kind: v.kind ?? "video",
      label: v.label,
      round: v.round ? Number(v.round) : null,
      duration_minutes: v.duration_minutes ? Number(v.duration_minutes) : null,
      location: v.location,
      interviewer: v.interviewer,
      ...("contact_id" in v ? { contact_id: v.contact_id } : {}),
      instructions: v.instructions,
      preparation: v.preparation,
      notes: v.notes,
    },
  };
}

/** Fields shared by scheduling an interview and changing one. */
function InterviewFields({
  id,
  app,
  interview,
}: {
  id: string;
  app: ApplicationDetail;
  interview?: InterviewOut;
}) {
  const text = (
    name: "label" | "location" | "interviewer",
    label: string,
    maxLength: number,
    placeholder?: string,
  ) => (
    <div className="field">
      <label htmlFor={`${id}-${name}`}>{label}</label>
      <input
        id={`${id}-${name}`}
        name={name}
        maxLength={maxLength}
        placeholder={placeholder}
        defaultValue={interview?.[name] ?? ""}
      />
    </div>
  );
  const area = (name: "instructions" | "preparation" | "notes", label: string, rows: number) => (
    <div className="field">
      <label htmlFor={`${id}-${name}`}>{label}</label>
      <textarea
        id={`${id}-${name}`}
        name={name}
        rows={rows}
        maxLength={name === "instructions" ? 5000 : 20000}
        defaultValue={interview?.[name] ?? ""}
      />
    </div>
  );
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
            defaultValue={isoToZonedInput(interview?.scheduled_at, interview?.timezone ?? null)}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-zone`}>Time zone in the invitation</label>
          <input
            id={`${id}-zone`}
            name="timezone"
            list={`${id}-zones`}
            maxLength={64}
            autoComplete="off"
            placeholder={Intl.DateTimeFormat().resolvedOptions().timeZone}
            defaultValue={interview?.timezone ?? ""}
            aria-describedby={`${id}-zone-hint`}
          />
          <datalist id={`${id}-zones`}>
            {Intl.supportedValuesOf("timeZone").map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
          <span className="hint" id={`${id}-zone-hint`}>
            Only if it is not yours
          </span>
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
          <label htmlFor={`${id}-round`}>Round</label>
          <input
            id={`${id}-round`}
            name="round"
            type="number"
            min={1}
            max={20}
            defaultValue={interview?.round ?? ""}
          />
        </div>
        {text("label", "Name of this step", 120, "For example: final with the team")}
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
        {text("location", "Location or video link", 500)}
        {text("interviewer", "Interviewer", 200)}
        <ContactChoice
          id={`${id}-contact`}
          label="Contact person"
          app={app}
          value={interview?.contact_id}
        />
      </div>
      {area("instructions", "What they asked you to do or bring", 2)}
      {area("preparation", "Preparation and questions", 3)}
      {area("notes", "Notes", 2)}
    </>
  );
}

/** Change or reschedule one interview; also the place for notes afterwards. */
function InterviewEdit({ app, interview, send, busy }: Row) {
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <Reveal label={interview.status === "scheduled" ? "Reschedule or edit" : "Edit or add notes"}>
      {(close) => (
        <form
          className="form"
          aria-label="Edit interview"
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const read = interviewBody(e.currentTarget);
            setProblem(read.problem ?? null);
            if (!read.body) return;
            const { reason } = formValues(e.currentTarget);
            const { scheduled_at, ...rest } = read.body;
            // The field holds whole minutes: send the time only when it was changed,
            // because a new time also means a new reminder.
            const minute = (iso: string) => Math.floor(Date.parse(iso) / 60_000);
            const moved = minute(scheduled_at) !== minute(interview.scheduled_at);
            const body = moved ? { scheduled_at, reason, ...rest } : rest;
            if (await send(`/interviews/${interview.id}`, "PATCH", body)) close();
          }}
        >
          <InterviewFields id={`i-${interview.id}`} app={app} interview={interview} />
          {interview.status === "scheduled" ? (
            <div className="field">
              <label htmlFor={`i-${interview.id}-reason`}>Why it moved</label>
              <input
                id={`i-${interview.id}-reason`}
                name="reason"
                maxLength={500}
                aria-describedby={`i-${interview.id}-reason-hint`}
              />
              <span className="hint" id={`i-${interview.id}-reason-hint`}>
                Kept in the history with the old time
              </span>
            </div>
          ) : null}
          {problem ? (
            <p className="error-text" role="alert">
              {problem}
            </p>
          ) : null}
          <button className="button button--small" type="submit" disabled={busy}>
            Save interview
          </button>
        </form>
      )}
    </Reveal>
  );
}

function Cancel({ interview, send, busy }: Omit<Row, "app">) {
  const id = `c-${interview.id}`;
  return (
    <Reveal label="Cancel interview">
      {(close) => (
        <form
          className="row row--end"
          aria-label="Cancel interview"
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const { reason } = formValues(e.currentTarget);
            const body = { status: "cancelled", reason };
            if (await send(`/interviews/${interview.id}`, "PATCH", body)) close();
          }}
        >
          <div className="field grow">
            <label htmlFor={id}>Why it was cancelled</label>
            <input id={id} name="reason" maxLength={500} />
          </div>
          <button className="button button--small button--danger" type="submit" disabled={busy}>
            Cancel this interview
          </button>
        </form>
      )}
    </Reveal>
  );
}

/** How it went, in the user's own words. Nobody else sees it. */
function Review({ interview, send, busy }: Omit<Row, "app">) {
  const review = interview.review;
  const id = `v-${interview.id}`;
  const area = (name: "went_well" | "to_improve" | "questions", label: string) => (
    <div className="field">
      <label htmlFor={`${id}-${name}`}>{label}</label>
      <textarea
        id={`${id}-${name}`}
        name={name}
        rows={2}
        maxLength={5000}
        defaultValue={review?.[name] ?? ""}
      />
    </div>
  );
  return (
    <>
      {review ? (
        <dl className="deflist small" aria-label="Your review">
          {review.rating ? (
            <>
              <dt>How it went</dt>
              <dd>
                {RATINGS[review.rating - 1]} ({review.rating} of 5)
              </dd>
            </>
          ) : null}
          {(
            [
              ["What went well", review.went_well],
              ["What to do differently", review.to_improve],
              ["What they asked", review.questions],
            ] as const
          ).map(([label, value]) =>
            value ? (
              <div key={label}>
                <dt>{label}</dt>
                <dd className="description">{value}</dd>
              </div>
            ) : null,
          )}
        </dl>
      ) : null}
      <Reveal label={review ? "Change your review" : "Review how it went"}>
        {(close) => (
          <form
            className="form"
            aria-label="Review how it went"
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const v = formValues(e.currentTarget);
              const body = {
                rating: v.rating ? Number(v.rating) : null,
                went_well: v.went_well,
                to_improve: v.to_improve,
                questions: v.questions,
              };
              if (await send(`/interviews/${interview.id}/review`, "PUT", body)) close();
            }}
          >
            <div className="field">
              <label htmlFor={`${id}-rating`}>How did it go?</label>
              <select id={`${id}-rating`} name="rating" defaultValue={review?.rating ?? ""}>
                <option value="">No rating</option>
                {RATINGS.map((label, i) => (
                  <option key={label} value={i + 1}>
                    {i + 1}: {label}
                  </option>
                ))}
              </select>
            </div>
            {area("went_well", "What went well")}
            {area("to_improve", "What to do differently next time")}
            {area("questions", "What they asked")}
            <button className="button button--small" type="submit" disabled={busy}>
              Save review
            </button>
            <span className="hint">
              Only you can see it. <a href="#follow-up">Write a thank-you or follow-up</a>
            </span>
          </form>
        )}
      </Reveal>
    </>
  );
}

function InterviewRow({ app, interview, send, busy }: Row) {
  const now = useNow();
  const over = now !== null && new Date(interview.scheduled_at).getTime() <= now;
  const contact = app.contacts.find((c) => c.id === interview.contact_id);
  const name = [interview.round ? `Round ${interview.round}` : null, interview.label]
    .filter(Boolean)
    .join(": ");
  return (
    <li className="with-when with-when--top">
      <DateLeaf iso={interview.scheduled_at} />
      <div className="stack stack--tight">
        <div>
          {name ? <p className="small">{name}</p> : null}
          <strong>
            {INTERVIEW_KIND_LABELS[interview.kind] ?? interview.kind},{" "}
            <When iso={interview.scheduled_at} />
          </strong>
          {interview.timezone ? (
            <InZone iso={interview.scheduled_at} timeZone={interview.timezone} />
          ) : null}
          <p className="small muted">
            {[
              humanize(interview.status),
              interview.duration_minutes ? `${interview.duration_minutes} min` : null,
              interview.interviewer ? `with ${interview.interviewer}` : null,
              contact ? `contact: ${contactName(contact)}` : null,
            ]
              .filter(Boolean)
              .join(", ")}
          </p>
        </div>
        {(
          [
            ["Where", interview.location],
            ["They asked", interview.instructions],
            ["Preparation", interview.preparation],
            ["Notes", interview.notes],
          ] as const
        ).map(([label, value]) =>
          value ? (
            <span key={label} className="small description">
              {label}: {value}
            </span>
          ) : null,
        )}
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
          </span>
        ) : null}
        {interview.status !== "cancelled" && over ? (
          <Review interview={interview} send={send} busy={busy} />
        ) : null}
        {interview.status !== "cancelled" ? (
          <InterviewEdit app={app} interview={interview} send={send} busy={busy} />
        ) : null}
        {interview.status === "scheduled" ? (
          <Cancel interview={interview} send={send} busy={busy} />
        ) : null}
      </div>
    </li>
  );
}

export function ApplicationInterviews({
  app,
  send,
  busy,
}: {
  app: ApplicationDetail;
  send: Send;
  busy: boolean;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <Section title="Interviews and assessments">
      {app.interviews.length === 0 ? (
        <p className="small muted">No interviews or assessments yet.</p>
      ) : null}
      <ul className="rows">
        {app.interviews.map((i) => (
          <InterviewRow key={i.id} app={app} interview={i} send={send} busy={busy} />
        ))}
      </ul>
      <Reveal label="Schedule an interview or assessment">
        {(close) => (
          <form
            className="form"
            aria-label="Schedule an interview or assessment"
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const read = interviewBody(e.currentTarget);
              setProblem(read.problem ?? null);
              if (read.body && (await send("/interviews", "POST", read.body))) close();
            }}
          >
            <InterviewFields id="i" app={app} />
            {problem ? (
              <p className="error-text" role="alert">
                {problem}
              </p>
            ) : null}
            <button className="button button--small" type="submit" disabled={busy}>
              Add interview
            </button>
          </form>
        )}
      </Reveal>
    </Section>
  );
}
