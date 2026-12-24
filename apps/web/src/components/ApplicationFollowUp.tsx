"use client";
/** When to write to the employer again, why, the message to send, and what came of it. */
import { useState, type FormEvent } from "react";

import type { ApplicationDetail, ComposedMessage } from "@/lib/api/types";
import {
  ACTIVITY_LABELS,
  EVIDENCE_SOURCES,
  FOLLOW_UP_CHANNELS,
  FOLLOW_UP_PURPOSES,
  TWO_WAY,
  dayToIso,
  eventLabel,
  isClosed,
  isUnsent,
  isoToLocalInput,
  localInputToIso,
} from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";
import { formatDate } from "@/lib/format";

import { ContactChoice } from "./ApplicationContacts";
import { Reveal, Section, formValues, type Send } from "./application-kit";
import { Day, When } from "./When";

type Props = { app: ApplicationDetail; send: Send; busy: boolean };

export function ChannelField({ id }: { id: string }) {
  return (
    <div className="field">
      <label htmlFor={id}>How you followed up</label>
      <select id={id} name="channel" defaultValue="email">
        {Object.entries(FOLLOW_UP_CHANNELS).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
    </div>
  );
}

function Reason({ id, hint }: { id: string; hint: string }) {
  return (
    <div className="field">
      <label htmlFor={id}>Reason</label>
      <input id={id} name="reason" maxLength={500} aria-describedby={`${id}-hint`} />
      <span className="hint" id={`${id}-hint`}>
        {hint}
      </span>
    </div>
  );
}

/** A few days later than now, at the same time of day. */
const later = (days: number) => {
  const at = new Date();
  at.setDate(at.getDate() + days);
  at.setSeconds(0, 0);
  return at.toISOString();
};

/** Say how the due follow-up ended, or move it. SCREED records it; it contacts nobody. */
export function FollowUpActions({ send, busy }: { send: Send; busy: boolean }) {
  return (
    <>
      <form
        className="row row--end"
        aria-label="Record this follow-up"
        onSubmit={(e: FormEvent<HTMLFormElement>) => {
          e.preventDefault();
          const channel = formValues(e.currentTarget).channel;
          void send("/follow-up", "POST", { outcome: "sent", channel });
        }}
      >
        <ChannelField id="n-channel" />
        <button className="button button--small" type="submit" disabled={busy}>
          I followed up
        </button>
      </form>
      <div className="row" role="group" aria-label="Move this follow-up">
        {(
          [
            [3, "In 3 days"],
            [7, "In a week"],
          ] as const
        ).map(([days, label]) => (
          <button
            key={days}
            type="button"
            className="button button--small button--secondary"
            disabled={busy}
            onClick={() => send("", "PATCH", { next_follow_up_at: later(days) })}
          >
            {label}
          </button>
        ))}
      </div>
      <Reveal label="Not needed">
        {(close) => (
          <form
            className="row row--end"
            aria-label="Drop this follow-up"
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const { reason } = formValues(e.currentTarget);
              if (await send("/follow-up", "POST", { outcome: "dismissed", reason })) close();
            }}
          >
            <Reason id="n-reason" hint="Optional. Kept in the history." />
            <button className="button button--small" type="submit" disabled={busy}>
              Drop it
            </button>
          </form>
        )}
      </Reveal>
    </>
  );
}

/** The date SCREED suggests, with the reason and the facts behind it. */
function Suggestion({ app, send, busy }: Props) {
  const { state, suggestion } = app.follow_up;
  if (!suggestion || state !== "suggested") return null;
  return (
    <div className="stack stack--tight" role="group" aria-label="Suggested follow-up">
      <p>
        <b>
          {suggestion.due
            ? "Suggested: follow up now"
            : `Suggested: follow up on ${formatDate(suggestion.on)}`}
        </b>
      </p>
      <p>{suggestion.reason}</p>
      <ul className="small" aria-label="What this is based on">
        {suggestion.evidence.map((fact) => (
          <li key={fact.label}>
            {fact.label} <span className="muted">({EVIDENCE_SOURCES[fact.source]})</span>
            {fact.quote ? <q className="description muted"> {fact.quote}</q> : null}
          </li>
        ))}
      </ul>
      {suggestion.general ? (
        <p className="small muted">
          The employer gave no date, so this is a recommendation. Choose another date below if you
          know better.
        </p>
      ) : null}
      <span className="row">
        <button
          type="button"
          className="button button--small"
          disabled={busy}
          onClick={() => send("", "PATCH", { next_follow_up_at: suggestion.at })}
        >
          {app.reminders_active ? "Remind me" : "Plan for"} <When mid iso={suggestion.at} />
        </button>
      </span>
      <Reveal label="Dismiss this suggestion">
        {(close) => (
          <form
            className="row row--end"
            aria-label="Dismiss this suggestion"
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const { reason } = formValues(e.currentTarget);
              if (await send("/follow-up/dismiss-suggestion", "POST", { reason })) close();
            }}
          >
            <Reason id="f-dismiss" hint="Optional. A new one comes when something changes." />
            <button className="button button--small" type="submit" disabled={busy}>
              Dismiss
            </button>
          </form>
        )}
      </Reveal>
    </div>
  );
}

/** A message to change and copy. SCREED never sends it. */
function Message({ app, send, busy }: Props) {
  const saved = app.follow_up.draft;
  const [subject, setSubject] = useState(saved?.subject ?? "");
  const [body, setBody] = useState(saved?.body ?? "");
  const [made, setMade] = useState<ComposedMessage | null>(null);
  const [state, setState] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [writing, setWriting] = useState(false);

  async function write(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    if (body.trim() && !window.confirm("Replace the text with a new message?")) return;
    const query = new URLSearchParams();
    if (v.purpose) query.set("purpose", v.purpose);
    if (v.contact_id) query.set("contact_id", v.contact_id);
    setWriting(true);
    setFailed(null);
    setState(null);
    try {
      const message = await api<ComposedMessage>(
        `me/applications/${app.id}/follow-up/message?${query}`,
      );
      setMade(message);
      setSubject(message.subject);
      setBody(message.body);
      setState("Message written. Check it before you send it yourself.");
    } catch (caught) {
      setFailed(errorMessage(caught));
    } finally {
      setWriting(false);
    }
  }

  async function copy(text: string, what: string) {
    try {
      await navigator.clipboard.writeText(text);
      setFailed(null);
      setState(`${what} copied.`);
    } catch {
      setFailed("Copying is not allowed here. Select the text and copy it yourself.");
    }
  }

  return (
    <div className="stack">
      <form className="row row--end" aria-label="Write a message" onSubmit={write}>
        <div className="field">
          <label htmlFor="f-purpose">Message for</label>
          <select id="f-purpose" name="purpose" defaultValue="">
            <option value="">What fits now</option>
            {Object.entries(FOLLOW_UP_PURPOSES).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <ContactChoice id="f-to" label="To" none="No name" app={app} />
        <button className="button button--small" type="submit" disabled={busy || writing}>
          {body ? "Write it again" : "Write a message"}
        </button>
      </form>
      <div aria-live="polite">
        {failed ? <p className="notice notice--error">{failed}</p> : null}
        {state && !failed ? <p className="small muted">{state}</p> : null}
      </div>
      {body || made ? (
        <form
          className="form"
          aria-label="Your message"
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            if (await send("/follow-up/draft", "PUT", { subject, body })) setState("Draft saved.");
          }}
        >
          {made?.missing.length ? (
            <div className="notice notice--warning">
              <p>It would be better with:</p>
              <ul>
                {made.missing.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <div className="field">
            <label htmlFor="f-subject">Subject</label>
            <input
              id="f-subject"
              value={subject}
              maxLength={300}
              onChange={(e) => setSubject(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="f-body">Message</label>
            <textarea
              id="f-body"
              rows={9}
              required
              maxLength={5000}
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
          </div>
          {made?.based_on.length ? (
            <p className="small muted">Written from: {made.based_on.join("; ")}.</p>
          ) : null}
          {made?.contact_email ? (
            <p className="small">
              Address you saved for {made.contact_name ?? "them"}: {made.contact_email}
            </p>
          ) : null}
          <span className="row">
            <button
              type="button"
              className="button button--small"
              onClick={() => copy(body, "Message")}
            >
              Copy message
            </button>
            <button
              type="button"
              className="button button--small button--secondary"
              onClick={() => copy(subject, "Subject")}
            >
              Copy subject
            </button>
            <button
              type="submit"
              className="button button--small button--secondary"
              disabled={busy || !body.trim()}
            >
              Save draft
            </button>
            {saved ? (
              <button
                type="button"
                className="button button--small button--ghost"
                disabled={busy}
                onClick={async () => {
                  if (!window.confirm("Delete this draft?")) return;
                  if (await send("/follow-up/draft", "DELETE")) {
                    setSubject("");
                    setBody("");
                    setMade(null);
                    setState("Draft deleted.");
                  }
                }}
              >
                Delete draft
              </button>
            ) : null}
          </span>
          <p className="small muted">
            SCREED does not send it. Send it yourself, then record it below.
          </p>
        </form>
      ) : null}
    </div>
  );
}

/** Follow-ups that were sent, and whether an answer came. */
function Sent({ app, send, busy }: Props) {
  const { sent } = app.follow_up;
  const waiting = sent.length > 0 && !sent[0]!.answered_at;
  return (
    <>
      {sent.length ? (
        <div>
          <h3>Follow-ups you sent</h3>
          <ul className="rows small" aria-label="Follow-ups you sent">
            {sent.map((one) => (
              <li key={one.event_id}>
                <Day iso={one.sent_at} />
                {one.channel ? `, ${FOLLOW_UP_CHANNELS[one.channel]?.toLowerCase()}` : ""}
                {one.note ? `: ${one.note}` : ""}
                <span className="muted">
                  {one.answered_at ? (
                    <>
                      . Answered <Day iso={one.answered_at} />
                      {one.answered_by
                        ? ` (${eventLabel({ kind: one.answered_by }).toLowerCase()})`
                        : ""}
                    </>
                  ) : (
                    ". No answer recorded"
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {waiting ? (
        <Reveal label="They answered">
          {(close) => (
            <form
              className="form"
              aria-label="Record their answer"
              onSubmit={async (e: FormEvent<HTMLFormElement>) => {
                e.preventDefault();
                const v = formValues(e.currentTarget);
                const ok = await send("/activity", "POST", {
                  kind: v.kind,
                  direction: "received",
                  occurred_at: dayToIso(v.day),
                  contact_id: v.contact_id,
                  note: v.note,
                  reply_by: v.reply_by ?? undefined,
                });
                if (ok) close();
              }}
            >
              <div className="grid-2">
                <div className="field">
                  <label htmlFor="a-kind">How they answered</label>
                  <select id="a-kind" name="kind">
                    {TWO_WAY.map((kind) => (
                      <option key={kind} value={kind}>
                        {ACTIVITY_LABELS[kind]}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="a-day">Day they answered</label>
                  <input id="a-day" name="day" type="date" aria-describedby="a-day-hint" />
                  <span className="hint" id="a-day-hint">
                    Today if you leave it empty
                  </span>
                </div>
                <ContactChoice id="a-contact" app={app} />
                <div className="field">
                  <label htmlFor="a-by">They will decide by</label>
                  <input id="a-by" name="reply_by" type="date" aria-describedby="a-by-hint" />
                  <span className="hint" id="a-by-hint">
                    If they gave a date
                  </span>
                </div>
              </div>
              <div className="field">
                <label htmlFor="a-note">What they said</label>
                <textarea id="a-note" name="note" rows={2} maxLength={500} />
              </div>
              <button className="button button--small" type="submit" disabled={busy}>
                Save their answer
              </button>
            </form>
          )}
        </Reveal>
      ) : null}
      {app.next_follow_up_at ? null : (
        <Reveal label="Record a follow-up you sent">
          {(close) => (
            <form
              className="form"
              aria-label="Record a follow-up you sent"
              onSubmit={async (e: FormEvent<HTMLFormElement>) => {
                e.preventDefault();
                const v = formValues(e.currentTarget);
                const ok = await send("/follow-up", "POST", {
                  outcome: "sent",
                  unplanned: true,
                  channel: v.channel,
                  sent_at: dayToIso(v.day),
                  contact_id: v.contact_id,
                });
                if (ok) close();
              }}
            >
              <div className="grid-2">
                <ChannelField id="u-channel" />
                <div className="field">
                  <label htmlFor="u-day">Day you sent it</label>
                  <input id="u-day" name="day" type="date" aria-describedby="u-day-hint" />
                  <span className="hint" id="u-day-hint">
                    Today if you leave it empty
                  </span>
                </div>
                <ContactChoice id="u-contact" app={app} />
              </div>
              <button className="button button--small" type="submit" disabled={busy}>
                Save follow-up you sent
              </button>
            </form>
          )}
        </Reveal>
      )}
    </>
  );
}

/** What the employer said about answering. It decides when a follow-up is suggested. */
function Employer({ app, send, busy }: Props) {
  const { posting_no_contact: quiet, posting_answer_time: answer } = app.follow_up;
  return (
    <Reveal label="What the employer said about answering">
      {(close) => (
        <form
          className="form"
          aria-label="What the employer said about answering"
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            const ok = await send("", "PATCH", {
              employer_reply_by: v.employer_reply_by,
              no_follow_up: v.no_follow_up !== null && v.no_follow_up !== undefined,
            });
            if (ok) close();
          }}
        >
          {[quiet, answer].filter(Boolean).map((quote) => (
            <p key={quote} className="small">
              The job description says: <q>{quote}</q>
            </p>
          ))}
          <div className="field">
            <label htmlFor="f-by">They answer by</label>
            <input
              id="f-by"
              name="employer_reply_by"
              type="date"
              defaultValue={app.employer_reply_by ?? ""}
              aria-describedby="f-by-hint"
            />
            <span className="hint" id="f-by-hint">
              No follow-up is suggested before this day is over.
            </span>
          </div>
          <label className="check">
            <input type="checkbox" name="no_follow_up" defaultChecked={app.no_follow_up ?? false} />
            <span>They asked not to be contacted</span>
          </label>
          <button className="button button--small" type="submit" disabled={busy}>
            Save what they said
          </button>
        </form>
      )}
    </Reveal>
  );
}

export function ApplicationFollowUp({ app, send, busy }: Props) {
  const plan = app.follow_up;
  const archived = app.archived_at !== null;
  const closed = isClosed(app.status) || archived;
  const active = !closed && !isUnsent(app.status);
  return (
    <Section title="Follow-up" id="follow-up">
      {active && !["suggested", "planned"].includes(plan.state) ? (
        <p className={plan.state === "blocked" ? "notice" : undefined}>{plan.message}</p>
      ) : null}
      {plan.warnings.map((warning) => (
        <p key={warning} className="notice notice--warning">
          {warning}
        </p>
      ))}
      {active ? <Suggestion app={app} send={send} busy={busy} /> : null}
      <form
        key={`${app.next_follow_up_at}|${app.follow_up_note}`}
        className="row row--end"
        aria-label="Plan a follow-up"
        onSubmit={(e: FormEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          void send("", "PATCH", {
            next_follow_up_at: v.next_follow_up_at ? localInputToIso(v.next_follow_up_at) : null,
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
            onClick={() => send("", "PATCH", { next_follow_up_at: null, follow_up_note: null })}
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
            : "No Telegram reminder is sent: reminders are off in your alert settings, or not yet available in SCREED. Follow-ups still show here and in /followups."}
      </p>
      {active ? (
        <>
          <Reveal
            label={plan.draft ? "Your draft message" : "Write the message"}
            startOpen={plan.draft !== null}
          >
            {() => <Message app={app} send={send} busy={busy} />}
          </Reveal>
          <Sent app={app} send={send} busy={busy} />
          <Employer app={app} send={send} busy={busy} />
        </>
      ) : null}
    </Section>
  );
}
