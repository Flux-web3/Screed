"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ApiError } from "@/lib/api/errors";
import type { ApplicationDetail } from "@/lib/api/types";
import {
  STATUSES,
  SUBMISSION_CHANNELS,
  isUnsent,
  localInputToIso,
  statusLabel,
} from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";

import { ContactFields } from "./ContactFields";

/** How an application was sent, in the user's own words. */
export function SubmissionFields({
  id,
  channel,
  reference,
}: {
  id: string;
  channel?: string | null;
  reference?: string | null;
}) {
  return (
    <>
      <div className="field">
        <label htmlFor={`${id}-channel`}>How you applied</label>
        <select id={`${id}-channel`} name="submission_channel" defaultValue={channel ?? ""}>
          <option value="">Not recorded</option>
          {Object.entries(SUBMISSION_CHANNELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-reference`}>Confirmation reference</label>
        <input
          id={`${id}-reference`}
          name="confirmation_reference"
          maxLength={200}
          autoComplete="off"
          defaultValue={reference ?? ""}
        />
      </div>
    </>
  );
}

type Similar = { id: string; message: string } | null;

/** Manual application form (a job found outside SCREED). */
export function ApplicationForm({ today }: { today: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [similar, setSimilar] = useState<Similar>(null);
  const [status, setStatus] = useState("applied");
  const sent = !isUnsent(status);

  async function submit(form: HTMLFormElement, confirmDistinct: boolean) {
    const data = new FormData(form);
    const value = (name: string) => {
      const v = String(data.get(name) ?? "").trim();
      return v === "" ? undefined : v;
    };
    const followUp = value("next_follow_up_at");
    const contact = {
      name: value("name"),
      role: value("role"),
      email: value("email"),
      phone: value("phone"),
      note: value("note"),
    };
    const body = {
      company_name: value("company_name"),
      job_title: value("job_title"),
      application_url: value("application_url"),
      location: value("location"),
      source: value("source"),
      applied_on: value("applied_on"),
      submission_channel: value("submission_channel"),
      confirmation_reference: value("confirmation_reference"),
      status: value("status") ?? "applied",
      deadline_on: value("deadline_on"),
      contacts: contact.name || contact.email || contact.phone || contact.note ? [contact] : [],
      notes: value("notes"),
      next_follow_up_at: followUp ? (localInputToIso(followUp) ?? undefined) : undefined,
      confirm_distinct: confirmDistinct || undefined,
    };
    setBusy(true);
    setError(null);
    try {
      const created = await api<ApplicationDetail>("me/applications", { method: "POST", body });
      router.push(`/applications/${created.id}`);
      router.refresh();
    } catch (caught) {
      if (caught instanceof ApiError && caught.extra.existing_application_id) {
        setSimilar({
          id: String(caught.extra.existing_application_id),
          message: caught.message,
        });
      } else {
        setError(errorMessage(caught));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="panel form"
      aria-label="New application"
      onSubmit={(e: FormEvent<HTMLFormElement>) => {
        e.preventDefault();
        void submit(e.currentTarget, false);
      }}
    >
      <div className="grid-2">
        <div className="field">
          <label htmlFor="f-company">Company *</label>
          <input id="f-company" name="company_name" required maxLength={200} />
        </div>
        <div className="field">
          <label htmlFor="f-title">Job title *</label>
          <input id="f-title" name="job_title" required maxLength={300} />
        </div>
        <div className="field">
          <label htmlFor="f-url">Job or application URL</label>
          <input
            id="f-url"
            name="application_url"
            type="url"
            maxLength={2048}
            placeholder="https://"
          />
        </div>
        <div className="field">
          <label htmlFor="f-status">Status</label>
          <select
            id="f-status"
            name="status"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {statusLabel(s)}
              </option>
            ))}
          </select>
        </div>
        {sent ? (
          <>
            <div className="field">
              <label htmlFor="f-applied">Application date</label>
              <input id="f-applied" name="applied_on" type="date" defaultValue={today} />
            </div>
            <SubmissionFields id="f" />
          </>
        ) : null}
        {sent ? null : (
          <div className="field">
            <label htmlFor="f-deadline">Last day to apply</label>
            <input id="f-deadline" name="deadline_on" type="date" />
          </div>
        )}
        <div className="field">
          <label htmlFor="f-location">Location</label>
          <input id="f-location" name="location" maxLength={200} />
        </div>
        <div className="field">
          <label htmlFor="f-source">Source</label>
          <input
            id="f-source"
            name="source"
            maxLength={100}
            placeholder="e.g. LinkedIn, referral"
          />
        </div>
      </div>
      <details>
        <summary>Contact and follow-up (optional)</summary>
        <ContactFields id="f" />
        <div className="grid-2">
          <div className="field">
            <label htmlFor="f-follow">Next follow-up</label>
            <input id="f-follow" name="next_follow_up_at" type="datetime-local" />
          </div>
        </div>
      </details>
      <div className="field">
        <label htmlFor="f-notes">Private notes</label>
        <textarea id="f-notes" name="notes" rows={4} maxLength={20000} />
      </div>
      {similar ? (
        <div className="notice notice--warning" role="alert">
          <p>{similar.message}.</p>
          <span className="row">
            {similar.id ? (
              <Link href={`/applications/${similar.id}`}>Open the existing one</Link>
            ) : null}
            <button
              type="button"
              className="button button--small button--secondary"
              disabled={busy}
              onClick={(e) => {
                const form = e.currentTarget.closest("form");
                if (form) void submit(form, true);
              }}
            >
              It is a different application, add it
            </button>
          </span>
        </div>
      ) : null}
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      <span className="row">
        <button className="button" type="submit" disabled={busy}>
          {busy ? "Saving…" : "Add application"}
        </button>
        <Link href="/applications">Cancel</Link>
      </span>
    </form>
  );
}
