"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";

import type { StarAnswer } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { CRITERION_LABELS, RULES_NOTE, asNotes } from "@/lib/prep";

import { Tick } from "./ui";

export type LinkOption = { kind: "experience" | "project" | "skill"; id: string; label: string };

const PARTS = [
  {
    name: "situation",
    label: "Situation",
    hint: "Where and when; the context in a sentence or two.",
  },
  { name: "task", label: "Task", hint: "What you were responsible for." },
  { name: "action", label: "Action", hint: "What you did, step by step, in first person." },
  {
    name: "result",
    label: "Result",
    hint: "What happened, and what you learned. Only real figures.",
  },
] as const;

/** Create or edit a STAR answer. Drafts with only a title can be saved. */
export function StarAnswerEditor({
  answer,
  options,
  planId,
  questionId,
  questionText,
  children,
}: {
  answer?: StarAnswer;
  options: LinkOption[];
  planId?: string;
  questionId?: string;
  questionText?: string;
  /** Further actions for a saved answer, shown beside it. */
  children?: ReactNode;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const linked = new Set((answer?.links ?? []).map((l) => `${l.kind}:${l.id}`));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const title = String(data.get("title") ?? "").trim();
    if (!title) {
      setError("Give the answer a short title so you can find it later.");
      return;
    }
    const text = (name: string) => {
      const value = String(data.get(name) ?? "").trim();
      return value || null;
    };
    const links = data.getAll("links").map((raw) => {
      const [kind, id] = String(raw).split(":");
      return { kind, id };
    });
    const competencies = String(data.get("competencies") ?? "")
      .split(",")
      .map((c) => c.trim())
      .filter(Boolean)
      .slice(0, 10);
    const body = {
      title,
      situation: text("situation"),
      task: text("task"),
      action: text("action"),
      result: text("result"),
      competencies,
      links,
    };
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      if (answer) {
        await api(`me/prep/answers/${answer.id}`, { method: "PATCH", body });
        setStatus("Saved.");
        router.refresh();
      } else {
        const created = await api<StarAnswer>("me/prep/answers", {
          method: "POST",
          body: { ...body, plan_id: planId ?? null },
        });
        if (questionId) {
          await api(`me/prep/questions/${questionId}/answer`, {
            method: "PUT",
            body: { answer_id: created.id },
          });
        }
        router.push(`/prep/answers/${created.id}${planId ? `?plan=${planId}` : ""}`);
      }
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const notes = asNotes(answer?.feedback);
  const editor = (
    <form className="panel form" onSubmit={(e) => void submit(e)} aria-label="STAR answer">
      {questionText && (
        <p className="onboard__why">
          <span className="small">Question</span>
          <br />
          <strong>{questionText}</strong>
        </p>
      )}
      <div className="field">
        <label htmlFor="star-title">Title *</label>
        <input id="star-title" name="title" maxLength={200} defaultValue={answer?.title ?? ""} />
      </div>
      {PARTS.map((part) => (
        <div key={part.name} className="star-part">
          <span className="steps__node" aria-hidden="true" data-done={Boolean(answer?.[part.name])}>
            {part.label[0]}
          </span>
          <div className="field">
            <label htmlFor={`star-${part.name}`}>{part.label}</label>
            <span id={`star-${part.name}-hint`} className="hint">
              {part.hint}
            </span>
            <textarea
              id={`star-${part.name}`}
              name={part.name}
              rows={part.name === "action" ? 5 : 3}
              maxLength={5000}
              aria-describedby={`star-${part.name}-hint`}
              defaultValue={(answer?.[part.name] as string | null | undefined) ?? ""}
            />
          </div>
        </div>
      ))}
      <div className="field">
        <label htmlFor="star-competencies">Competencies it shows (comma separated)</label>
        <input
          id="star-competencies"
          name="competencies"
          defaultValue={(answer?.competencies ?? []).join(", ")}
          placeholder="e.g. Ownership, Python"
        />
      </div>
      <fieldset>
        <legend>Based on (from your profile)</legend>
        {options.length === 0 ? (
          <p className="small muted">
            Your profile has no experience, projects or skills yet.{" "}
            <Link href="/profile/experience">Add them</Link> to link answers to them.
          </p>
        ) : (
          <div className="checks">
            {options.map((o) => (
              <label key={`${o.kind}:${o.id}`}>
                <input
                  type="checkbox"
                  name="links"
                  value={`${o.kind}:${o.id}`}
                  defaultChecked={linked.has(`${o.kind}:${o.id}`)}
                />
                <span>
                  {o.label} <span className="muted">({o.kind})</span>
                </span>
              </label>
            ))}
          </div>
        )}
      </fieldset>
      {error && (
        <p role="alert" className="notice notice--error">
          {error}
        </p>
      )}
      {status && (
        <p role="status" className="notice notice--success">
          {status}
        </p>
      )}
      <div className="form__actions">
        <button className="button" disabled={busy}>
          {busy ? "Saving…" : answer ? "Save answer" : "Save draft"}
        </button>
      </div>
    </form>
  );
  if (!answer) return editor;
  return (
    <div className="split">
      {editor}
      <div className="stack">
        <section className="panel" aria-labelledby="h-coach">
          <h2 id="h-coach">Coaching notes</h2>
          <ul className="rows" aria-label="Coaching notes">
            {notes.map((n, i) => (
              <li key={i} className="with-tick small">
                <Tick status={n.status === "good" ? "done" : "partial"}>
                  {n.status === "good" ? "✓" : "!"}
                </Tick>
                <div>
                  <strong>{CRITERION_LABELS[n.criterion] ?? n.criterion}</strong>{" "}
                  <span className="muted">{n.status === "good" ? "Looks good" : "To improve"}</span>
                  <p>{n.message}</p>
                </div>
              </li>
            ))}
          </ul>
          {answer.links.length > 0 && (
            <p className="small">Your evidence: {answer.links.map((l) => l.label).join("; ")}</p>
          )}
          <p className="small muted">{RULES_NOTE}</p>
        </section>
        {children}
      </div>
    </div>
  );
}
