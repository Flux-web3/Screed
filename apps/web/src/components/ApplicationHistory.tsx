"use client";

import { useState, type FormEvent } from "react";

import type { ApplicationDetail, ApplicationEventOut } from "@/lib/api/types";
import {
  ACTIVITY_LABELS,
  ACTIVITY_STATUS,
  STATUSES,
  TWO_WAY,
  dayToIso,
  eventLabel,
  isoToLocalInput,
  statusLabel,
} from "@/lib/applications";

import { contactName } from "./ApplicationContacts";
import { Section, formValues, type Send } from "./application-kit";
import { Day, When } from "./When";

const VIA_LABELS: Record<string, string> = { miniapp: "the Mini App", telegram: "the bot" };

/** One entry in words. Used by an application's own history and by the common timeline. */
export function EventText({ event, contact }: { event: ApplicationEventOut; contact?: string }) {
  const fields = (event.details as { fields?: unknown }).fields;
  const was = event.original_occurred_at;
  return (
    <>
      <div>
        <span className={event.retracted ? "struck" : undefined}>
          {eventLabel(event)}
          {event.kind === "status_changed"
            ? `: ${statusLabel(event.from_status ?? "")} → ${statusLabel(event.to_status ?? "")}`
            : ""}
          {Array.isArray(fields) ? ` (${fields.join(", ").replaceAll("_", " ")})` : ""}
          {contact ? `, ${contact}` : ""}
        </span>
        {event.retracted ? " (taken back)" : ""}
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
      {event.corrections.length ? (
        <details className="muted">
          <summary>
            Corrected{" "}
            {event.corrections.length === 1 ? "once" : `${event.corrections.length} times`}
          </summary>
          <ul>
            <li>
              First recorded
              {was ? (
                <>
                  {" "}
                  for <Day iso={was} />
                </>
              ) : null}
              {event.original_note ? `: “${event.original_note}”` : ", without a note"}
            </li>
            {event.corrections.map((c) => (
              <li key={c.created_at}>
                <When iso={c.created_at} />:{" "}
                {c.retracted ? (
                  "taken back"
                ) : (
                  <>
                    <Day iso={c.occurred_at} />
                    {c.note ? `, “${c.note}”` : ", without a note"}
                  </>
                )}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </>
  );
}

function ContactChoice({
  id,
  app,
  value,
}: {
  id: string;
  app: ApplicationDetail;
  value?: string | null;
}) {
  if (!app.contacts.length) return null;
  return (
    <div className="field">
      <label htmlFor={id}>With</label>
      <select id={id} name="contact_id" defaultValue={value ?? ""}>
        <option value="">Nobody in particular</option>
        {app.contacts.map((c) => (
          <option key={c.id} value={c.id}>
            {contactName(c)}
          </option>
        ))}
      </select>
    </div>
  );
}

/** Correct an entry. The first version stays readable under it. */
function Correct({
  app,
  event,
  send,
  busy,
}: {
  app: ApplicationDetail;
  event: ApplicationEventOut;
  send: Send;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  const day = isoToLocalInput(event.occurred_at).slice(0, 10);
  const id = `x-${event.id}`;
  const save = (body: unknown) => send(`/events/${event.id}/correct`, "POST", body);
  return (
    <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        Correct<span className="visually-hidden"> {eventLabel(event)}</span>
      </summary>
      {open ? (
        <form
          className="form"
          aria-label={`Correct ${eventLabel(event)}`}
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            const body: Record<string, unknown> = { note: v.note };
            // A day is all the form shows: the time stays unless the day was changed.
            if (v.day && v.day !== day)
              body.occurred_at = dayToIso(v.day) ?? new Date().toISOString();
            if ("contact_id" in v) body.contact_id = v.contact_id;
            if (await save(body)) setOpen(false);
          }}
        >
          <div className="grid-2">
            <div className="field">
              <label htmlFor={`${id}-day`}>Day it happened</label>
              <input id={`${id}-day`} name="day" type="date" defaultValue={day} required />
            </div>
            <ContactChoice id={`${id}-contact`} app={app} value={event.contact_id} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-note`}>Note</label>
            <textarea
              id={`${id}-note`}
              name="note"
              rows={2}
              maxLength={500}
              defaultValue={event.note ?? ""}
            />
          </div>
          <span className="row">
            <button className="button button--small" type="submit" disabled={busy}>
              Save correction
            </button>
            {event.kind === "status_changed" ? null : (
              <button
                type="button"
                className="button button--small button--secondary"
                disabled={busy}
                onClick={async () => {
                  if (await save({ retracted: !event.retracted })) setOpen(false);
                }}
              >
                {event.retracted ? "It did happen" : "It did not happen"}
              </button>
            )}
          </span>
        </form>
      ) : null}
    </details>
  );
}

/** Record something that happened outside SCREED. */
function LogActivity({ app, send, busy }: { app: ApplicationDetail; send: Send; busy: boolean }) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState("email");
  const usual = ACTIVITY_STATUS[kind];
  // Only ever offered forward: an offer is not undone by an older assessment.
  const moves =
    usual && app.status !== usual && STATUSES.indexOf(app.status as never) < STATUSES.indexOf(usual)
      ? usual
      : null;
  return (
    <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Record what happened</summary>
      {open ? (
        <form
          className="form"
          aria-label="Record what happened"
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            const ok = await send("/activity", "POST", {
              kind,
              direction: v.direction ?? undefined,
              occurred_at: dayToIso(v.day),
              contact_id: v.contact_id,
              note: v.note,
              status: moves && v.move ? moves : undefined,
            });
            if (ok) setOpen(false);
          }}
        >
          <div className="grid-2">
            <div className="field">
              <label htmlFor="l-kind">What</label>
              <select id="l-kind" value={kind} onChange={(e) => setKind(e.target.value)}>
                {Object.entries(ACTIVITY_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            {TWO_WAY.includes(kind) ? (
              <div className="field">
                <label htmlFor="l-direction">From</label>
                <select id="l-direction" name="direction" defaultValue="received">
                  <option value="received">Them to you</option>
                  <option value="sent">You to them</option>
                </select>
              </div>
            ) : null}
            <div className="field">
              <label htmlFor="l-day">Day it happened</label>
              <input id="l-day" name="day" type="date" aria-describedby="l-day-hint" />
              <span className="hint" id="l-day-hint">
                Today if you leave it empty
              </span>
            </div>
            <ContactChoice id="l-contact" app={app} />
          </div>
          <div className="field">
            <label htmlFor="l-note">{kind === "note" ? "Note *" : "Note"}</label>
            <textarea id="l-note" name="note" rows={2} maxLength={500} required={kind === "note"} />
          </div>
          {moves ? (
            <label className="check">
              <input type="checkbox" name="move" defaultChecked />
              <span>Also move this application to {statusLabel(moves)}</span>
            </label>
          ) : null}
          <button className="button button--small" type="submit" disabled={busy}>
            Add to history
          </button>
        </form>
      ) : null}
    </details>
  );
}

export function ApplicationHistory({
  app,
  send,
  busy,
}: {
  app: ApplicationDetail;
  send: Send;
  busy: boolean;
}) {
  const archived = app.archived_at !== null;
  const names = new Map(app.contacts.map((c) => [c.id, contactName(c)]));
  return (
    <Section title="History">
      <p className="small muted">
        What you and SCREED recorded. Employers do not report to SCREED, so nothing here is
        confirmed by them.
      </p>
      {archived ? null : <LogActivity app={app} send={send} busy={busy} />}
      <ol className="timeline" aria-label="Application history">
        {app.events.map((event) => (
          <li key={event.id}>
            <EventText event={event} contact={names.get(event.contact_id ?? "")} />
            {event.correctable && !archived ? (
              <Correct app={app} event={event} send={send} busy={busy} />
            ) : null}
          </li>
        ))}
      </ol>
    </Section>
  );
}
