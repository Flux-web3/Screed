"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { ResumeDetail, ResumeItem } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { LANGUAGE_LEVELS, SECTION_LABELS } from "@/lib/profile";

/** Fields the user can correct per section (payload keys). */
const EDITABLE: Record<
  string,
  { name: string; label: string; type?: "date" | "textarea" | "level" }[]
> = {
  contact: [{ name: "value", label: "Link" }],
  headline: [{ name: "headline", label: "Headline" }],
  summary: [{ name: "summary", label: "Summary", type: "textarea" }],
  experience: [
    { name: "title", label: "Job title" },
    { name: "company", label: "Company" },
    { name: "start_date", label: "Start", type: "date" },
    { name: "end_date", label: "End", type: "date" },
  ],
  education: [
    { name: "institution", label: "Institution" },
    { name: "qualification", label: "Qualification" },
    { name: "field_of_study", label: "Field of study" },
    { name: "end_date", label: "Finished", type: "date" },
  ],
  certification: [
    { name: "name", label: "Name" },
    { name: "issuer", label: "Issuer" },
    { name: "issued_on", label: "Issued", type: "date" },
  ],
  project: [
    { name: "name", label: "Name" },
    { name: "url", label: "Link" },
    { name: "description", label: "Description", type: "textarea" },
  ],
  skill: [{ name: "name", label: "Skill" }],
  language: [
    { name: "language", label: "Language" },
    { name: "proficiency", label: "Proficiency", type: "level" },
  ],
};

function show(value: unknown): string {
  if (value == null || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.join("; ") : "—";
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value);
}

function confidenceLabel(c: number): string {
  if (c >= 0.75) return "high";
  if (c >= 0.5) return "medium";
  return "low";
}

function ItemCard({
  resumeId,
  item,
  onChanged,
}: {
  resumeId: string;
  item: ResumeItem;
  onChanged: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fields = EDITABLE[item.section] ?? [];
  const payload = item.payload as Record<string, unknown>;
  const title = String(
    payload.title ??
      payload.name ??
      payload.institution ??
      payload.language ??
      payload.headline ??
      payload.value ??
      SECTION_LABELS[item.section],
  );

  async function decide(
    decision: "accept" | "reject",
    edits?: Record<string, unknown>,
    confirm = true,
  ) {
    setBusy(true);
    setError(null);
    try {
      await api(`me/resumes/${resumeId}/items/${item.id}`, {
        method: "POST",
        body: { decision, edits, confirm },
      });
      onChanged();
    } catch (caught) {
      setError(errorMessage(caught));
      if (decision === "accept") setEditing(true);
    } finally {
      setBusy(false);
    }
  }

  function submitEdits(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const edits: Record<string, unknown> = {};
    for (const field of fields) {
      const value = String(data.get(field.name) ?? "").trim();
      edits[field.name] = value === "" ? null : value;
    }
    void decide("accept", edits);
  }

  const decided = item.decision !== "pending";
  return (
    <li
      className="card stack"
      style={{ gap: 6, opacity: decided ? 0.7 : 1 }}
      aria-label={`${SECTION_LABELS[item.section]}: ${title}`}
    >
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div>
          <span className="tag small">{SECTION_LABELS[item.section]}</span> <strong>{title}</strong>
        </div>
        <span className="small muted" title={`Rule: ${item.rule}`}>
          Confidence: {confidenceLabel(item.confidence)}
        </span>
      </div>
      <dl className="facts small">
        {Object.entries(payload)
          .filter(
            ([key]) =>
              !["listed_in", "start_precision", "end_precision", "date_text", "kind"].includes(key),
          )
          .map(([key, value]) => (
            <div key={key}>
              <dt>{key.replace(/_/g, " ")}</dt>
              <dd>{show(value)}</dd>
            </div>
          ))}
      </dl>
      {item.section === "skill" && payload.listed_in === "mentioned" ? (
        <p className="small muted">Mentioned in your experience text, not in a skills list.</p>
      ) : null}
      {item.source_excerpt ? (
        <p className="small muted">
          From the document: <q>{item.source_excerpt}</q>
        </p>
      ) : null}
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      {decided ? (
        <p className="small">
          {item.decision === "accepted" ? "✓ Added to your profile" : "✗ Rejected"}
        </p>
      ) : editing ? (
        <form className="stack" onSubmit={submitEdits} aria-label="Correct and accept">
          <div className="grid-2">
            {fields.map((field) => {
              const id = `e-${item.id}-${field.name}`;
              const value = payload[field.name];
              const text = typeof value === "string" ? value : "";
              return (
                <div key={field.name} className="field">
                  <label htmlFor={id}>{field.label}</label>
                  {field.type === "textarea" ? (
                    <textarea id={id} name={field.name} rows={3} defaultValue={text} />
                  ) : field.type === "level" ? (
                    <select id={id} name={field.name} defaultValue={text}>
                      {LANGUAGE_LEVELS.map((l) => (
                        <option key={l.value} value={l.value}>
                          {l.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id={id}
                      name={field.name}
                      type={field.type === "date" ? "date" : "text"}
                      defaultValue={text}
                    />
                  )}
                </div>
              );
            })}
          </div>
          <div className="row">
            <button className="button button--small" type="submit" disabled={busy}>
              Save and accept
            </button>
            <button
              className="button button--small button--secondary"
              type="button"
              onClick={() => setEditing(false)}
            >
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <div className="row">
          <button
            className="button button--small"
            type="button"
            disabled={busy}
            onClick={() => void decide("accept")}
          >
            Accept
          </button>
          <button
            className="button button--small button--secondary"
            type="button"
            disabled={busy}
            onClick={() => setEditing(true)}
          >
            Edit
          </button>
          {item.section === "skill" ? (
            <button
              className="button button--small button--secondary"
              type="button"
              disabled={busy}
              onClick={() => void decide("accept", undefined, false)}
              title="Keep it, marked as not confirmed"
            >
              Keep unconfirmed
            </button>
          ) : null}
          <button
            className="button button--small button--danger"
            type="button"
            disabled={busy}
            onClick={() => void decide("reject")}
          >
            Reject
          </button>
        </div>
      )}
    </li>
  );
}

export function ResumeReview({ resume }: { resume: ResumeDetail }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const pending = resume.items.filter((i) => i.decision === "pending").length;

  async function finish() {
    if (
      pending > 0 &&
      !window.confirm(
        `${pending} item(s) are still pending and will be discarded. Finish the review?`,
      )
    )
      return;
    try {
      await api(`me/resumes/${resume.id}/finish`, { method: "POST" });
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }

  const sections = Array.from(new Set(resume.items.map((i) => i.section)));
  return (
    <div className="stack">
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      {resume.status !== "reviewed" && resume.items.length > 0 ? (
        <div className="notice row" style={{ justifyContent: "space-between" }}>
          <span className="small">
            {pending} of {resume.items.length} item(s) waiting. Accepted items are added to your
            profile; finishing deletes everything else extracted from this file.
          </span>
          <button className="button button--small" type="button" onClick={() => void finish()}>
            Finish review
          </button>
        </div>
      ) : null}
      {sections.map((section) => (
        <section key={section} aria-label={SECTION_LABELS[section]} className="stack">
          <h2 style={{ fontSize: "1rem", margin: 0 }}>{SECTION_LABELS[section]}</h2>
          <ul className="list-plain stack">
            {resume.items
              .filter((i) => i.section === section)
              .map((item) => (
                <ItemCard
                  key={item.id}
                  resumeId={resume.id}
                  item={item}
                  onChanged={() => router.refresh()}
                />
              ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
