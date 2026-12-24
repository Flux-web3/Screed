"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ApiError } from "@/lib/api/errors";
import type { ApplicationDetail, CaptureOut } from "@/lib/api/types";
import { STATUSES, isUnsent, statusLabel } from "@/lib/applications";
import { api, errorMessage } from "@/lib/client";

import { SubmissionFields } from "./ApplicationForm";
import { formValues } from "./application-kit";
import { ReadField, VacancyFields, vacancyBody, type Proposals } from "./VacancyFields";

const READ_FROM: Record<string, string> = {
  url: "SCREED kept the link and did not open the page, so most fields are empty.",
  text: "Read from the text you gave.",
  file: "Read from your file. The file itself was not kept.",
  image: "Read from your picture on this device. Pictures are easily misread: check every field.",
};
/** Refusals the user may overrule: it can really be another application. */
const DISTINCT = ["similar_application", "same_link", "previous_attempt"];

/** What was read, for the user to check. Only this turns it into an application. */
export function CaptureReview({ capture }: { capture: CaptureOut }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [clash, setClash] = useState<{ id: string; message: string; distinct: boolean } | null>(
    null,
  );
  const [status, setStatus] = useState("preparing");
  const [linked, setLinked] = useState(false);
  const proposals = capture.proposals as Proposals;
  const value = (name: string) => String(proposals[name]?.value ?? "");
  const values = {
    ...Object.fromEntries(Object.entries(proposals).map(([k, p]) => [k, p.value])),
    description: capture.description,
  };
  const job = capture.matched_job;

  async function submit(form: HTMLFormElement, confirmDistinct: boolean) {
    const v = formValues(form);
    setBusy(true);
    setError(null);
    setClash(null);
    try {
      const created = await api<ApplicationDetail>(`me/captures/${capture.id}/confirm`, {
        method: "POST",
        body: {
          ...vacancyBody(v),
          job_title: v.job_title,
          company_name: v.company_name,
          location: v.location,
          source: v.source,
          application_url: v.application_url,
          deadline_on: v.deadline_on,
          job_id: linked && job ? job.id : undefined,
          status,
          applied_on: v.applied_on ?? undefined,
          submission_channel: v.submission_channel ?? undefined,
          confirmation_reference: v.confirmation_reference ?? undefined,
          confirm_distinct: confirmDistinct || undefined,
        },
      });
      router.push(`/applications/${created.id}`);
      router.refresh();
    } catch (caught) {
      if (caught instanceof ApiError && caught.extra.existing_application_id) {
        setClash({
          id: String(caught.extra.existing_application_id),
          message: caught.message,
          distinct: DISTINCT.includes(caught.code),
        });
      } else {
        setError(errorMessage(caught));
      }
      setBusy(false);
    }
  }

  const field = (
    name: string,
    label: string,
    props: React.InputHTMLAttributes<HTMLInputElement> = {},
  ) => (
    <ReadField id="v" name={name} label={label} proposal={proposals[name]}>
      {(tied) => <input {...tied} {...props} defaultValue={value(name)} />}
    </ReadField>
  );

  return (
    <form
      className="stack"
      aria-label="Check the vacancy"
      onSubmit={(e: FormEvent<HTMLFormElement>) => {
        e.preventDefault();
        void submit(e.currentTarget, false);
      }}
    >
      <p className="notice">
        {READ_FROM[capture.method]} Correct what is wrong. What is empty was not found: leave it
        empty if you do not know it.
      </p>
      {capture.warnings.length ? (
        <section
          className={`notice notice--${capture.warnings[0]!.level === "high" ? "error" : "warning"}`}
          aria-label="Before you trust this vacancy"
        >
          <p>
            <strong>Before you trust this vacancy</strong>
          </p>
          <ul>
            {capture.warnings.map((warning) => (
              <li key={warning.code}>
                {warning.message}
                {warning.excerpt ? (
                  <>
                    {" "}
                    <q>{warning.excerpt}</q>
                  </>
                ) : null}
              </li>
            ))}
          </ul>
          <p>
            SCREED looks only at the wording and the address. It cannot tell whether a job is real.
          </p>
        </section>
      ) : null}
      {capture.origin?.note ? <p className="notice">{capture.origin.note}</p> : null}
      {capture.already_tracked.length ? (
        <div className="notice notice--warning">
          <p>You already track what looks like the same vacancy:</p>
          <ul>
            {capture.already_tracked.map((app) => (
              <li key={app.id}>
                <Link href={`/applications/${app.id}`}>
                  {app.job_title}, {app.company_name}
                </Link>{" "}
                ({app.archived_at ? "archived" : statusLabel(app.status).toLowerCase()})
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {job ? (
        <div className="notice">
          <p>
            SCREED lists a job under this link:{" "}
            <Link href={`/jobs/${job.id}`}>
              {job.title}
              {job.company_name ? `, ${job.company_name}` : ""}
            </Link>
            {job.status === "closed" ? " (closed)" : ""}.
          </p>
          <label className="check">
            <input type="checkbox" checked={linked} onChange={(e) => setLinked(e.target.checked)} />
            <span>It is this job. Link my application to it and use its title and company.</span>
          </label>
        </div>
      ) : null}

      <section className="panel form" aria-labelledby="v-job">
        <h2 id="v-job">The job</h2>
        <div className="grid-2">
          {field("job_title", "Job title *", { required: !linked, maxLength: 300 })}
          {field("company_name", "Company *", { required: !linked, maxLength: 200 })}
          {field("location", "Location", { maxLength: 200 })}
          {field("deadline_on", "Last day to apply", { type: "date" })}
          {field("application_url", "Link to apply", { type: "url", maxLength: 2048 })}
          {field("source", "Where you found it", { maxLength: 100 })}
        </div>
      </section>

      <section className="panel form" aria-labelledby="v-details">
        <h2 id="v-details">Pay, terms and requirements</h2>
        <VacancyFields id="v" values={values} proposals={proposals} />
      </section>

      <section className="panel form" aria-labelledby="v-status">
        <h2 id="v-status">Where you are with it</h2>
        <div className="grid-2">
          <div className="field">
            <label htmlFor="v-stage">Status</label>
            <select id="v-stage" value={status} onChange={(e) => setStatus(e.target.value)}>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {statusLabel(s)}
                </option>
              ))}
            </select>
          </div>
          {isUnsent(status) ? null : (
            <>
              <div className="field">
                <label htmlFor="v-applied">Date you applied</label>
                <input id="v-applied" name="applied_on" type="date" />
              </div>
              <SubmissionFields id="v" />
            </>
          )}
        </div>
        <p className="small muted">
          SCREED does not apply for you, and it cannot check with the employer whether an
          application arrived.
        </p>
      </section>

      {clash ? (
        <div className="notice notice--warning" role="alert">
          <p>{clash.message}.</p>
          <span className="row">
            <Link href={`/applications/${clash.id}`}>Open the existing one</Link>
            {clash.distinct ? (
              <button
                type="button"
                className="button button--small button--secondary"
                disabled={busy}
                onClick={(e) => {
                  const form = e.currentTarget.closest("form");
                  if (form?.reportValidity()) void submit(form, true);
                }}
              >
                It is a different application, add it
              </button>
            ) : null}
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
          {busy ? "Saving…" : "Save to my applications"}
        </button>
        <button
          type="button"
          className="button button--secondary"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await api(`me/captures/${capture.id}`, { method: "DELETE" });
              router.push("/applications/new");
              router.refresh();
            } catch (caught) {
              setError(errorMessage(caught));
              setBusy(false);
            }
          }}
        >
          Discard
        </button>
      </span>
    </form>
  );
}
