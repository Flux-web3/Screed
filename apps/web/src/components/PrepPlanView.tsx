"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { PracticeSessionDetail, PrepPlanDetail, StarAnswer } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import {
  CATEGORIES,
  EVIDENCE_LABELS,
  SKILL_STATUS,
  categoryLabel,
  progressShare,
  progressText,
} from "@/lib/prep";

/** A preparation plan: requirements, evidence, checklist, questions and practice. */
export function PrepPlanView({ plan, answers }: { plan: PrepPlanDetail; answers: StarAnswer[] }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function call(path: string, init: Parameters<typeof api>[1], done?: string) {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      const result = await api<unknown>(path, init);
      if (done) setStatus(done);
      router.refresh();
      return result;
    } catch (caught) {
      setError(errorMessage(caught));
      return null;
    } finally {
      setBusy(false);
    }
  }

  const base = `me/prep/plans/${plan.id}`;
  const req = plan.requirements as {
    responsibilities?: string[];
    required?: string[];
    preferred?: string[];
    captured_at?: string;
  };

  async function addTask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const label = String(new FormData(form).get("label") ?? "").trim();
    if (!label) return setError("Write the task first.");
    if (await call(`${base}/tasks`, { method: "POST", body: { label } }, "Task added."))
      form.reset();
  }

  async function addQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const text = String(data.get("text") ?? "").trim();
    if (text.length < 5) return setError("Write the question (at least 5 characters).");
    const body = { category: String(data.get("category")), text };
    if (await call(`${base}/questions`, { method: "POST", body }, "Question added.")) form.reset();
  }

  async function saveNotes(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const notes = String(new FormData(event.currentTarget).get("notes") ?? "");
    await call(base, { method: "PATCH", body: { notes: notes || null } }, "Notes saved.");
  }

  async function practice(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const session = await api<PracticeSessionDetail>("me/prep/practice", {
        method: "POST",
        body: {
          plan_id: plan.id,
          category: String(data.get("category")),
          count: Number(data.get("count")),
        },
      });
      router.push(`/prep/practice/${session.id}`);
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  async function remove() {
    if (!window.confirm("Delete this plan with its checklist and questions? Answers stay.")) return;
    if ((await call(base, { method: "DELETE" })) !== null) router.push("/prep");
  }

  const grouped = CATEGORIES.map((c) => ({
    ...c,
    items: plan.questions.filter((q) => q.category === c.value),
  }));

  return (
    <div className="stack" style={{ gap: 24 }}>
      <header className="stack" style={{ gap: 6 }}>
        <p className="small">
          <Link href="/prep">Interview preparation</Link>
        </p>
        <h1 style={{ margin: 0 }}>{plan.title}</h1>
        <p className="small muted">
          {plan.job_title}
          {plan.company_name ? ` · ${plan.company_name}` : ""}
          {plan.interview
            ? ` · Interview ${new Date(plan.interview.scheduled_at).toLocaleString()}`
            : ""}
          {plan.status === "archived" ? " · Archived" : ""}
        </p>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          {plan.application_id && (
            <Link
              className="button button--secondary button--small"
              href={`/applications/${plan.application_id}`}
            >
              Open application
            </Link>
          )}
          {plan.job_id && (
            <Link className="button button--secondary button--small" href={`/jobs/${plan.job_id}`}>
              Open job
            </Link>
          )}
        </div>
        <div aria-label="Checklist progress">
          <progress
            max={1}
            value={progressShare(plan.progress)}
            aria-valuetext={progressText(plan.progress)}
            style={{ width: "100%" }}
          />
          <p className="small">
            {progressText(plan.progress)} · {plan.progress.answered} of {plan.progress.questions}{" "}
            questions with an answer · {plan.progress.practice_sessions} practice session(s)
          </p>
        </div>
        <p className="small muted">
          Prepared against profile version {plan.profile_version ?? "—"}
          {req.captured_at
            ? ` and the listing as of ${new Date(req.captured_at).toLocaleDateString()}`
            : ""}
          . Private to you.
        </p>
      </header>

      {status && (
        <p role="status" className="notice notice--success">
          {status}
        </p>
      )}
      {error && (
        <p role="alert" className="notice notice--error">
          {error}
        </p>
      )}

      <section className="card stack" aria-labelledby="h-role">
        <h2 id="h-role" style={{ fontSize: "1.1rem", margin: 0 }}>
          The role and your evidence
        </h2>
        {!plan.job_id && (
          <p className="small muted">
            This plan is for an application without a SCREED listing, so there are no listed
            requirements. Add your own questions and tasks below.
          </p>
        )}
        {(req.responsibilities?.length ?? 0) > 0 && (
          <div>
            <h3 style={{ fontSize: "1rem" }}>Key responsibilities</h3>
            <ul>
              {req.responsibilities!.slice(0, 8).map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}
        {(req.required?.length ?? 0) > 0 && (
          <div>
            <h3 style={{ fontSize: "1rem" }}>Required</h3>
            <ul>
              {req.required!.slice(0, 8).map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}
        {plan.skills.length > 0 && (
          <div>
            <h3 style={{ fontSize: "1rem" }}>Skills in the listing</h3>
            <ul
              className="stack"
              style={{ gap: 4, listStyle: "none", padding: 0 }}
              aria-label="Skills in the listing"
            >
              {plan.skills.map((s) => (
                <li key={s.skill}>
                  <strong>{s.skill}</strong> — {SKILL_STATUS[s.status]}
                  {s.evidence.length > 0 && (
                    <span className="small muted">
                      {" "}
                      (
                      {s.evidence
                        .slice(0, 2)
                        .map((e) => String((e as { label?: string }).label ?? ""))
                        .join("; ")}
                      )
                    </span>
                  )}
                </li>
              ))}
            </ul>
            <p className="small muted">
              “Not in your profile” means your profile does not show it yet. It is not an assessment
              of whether you are qualified.
            </p>
          </div>
        )}
        <div>
          <h3 style={{ fontSize: "1rem" }}>Relevant experience in your profile</h3>
          {plan.related_experience.length ? (
            <ul>
              {plan.related_experience.map((e) => (
                <li key={String(e.id)}>
                  {String(e.title)}
                  {e.company ? ` at ${String(e.company)}` : ""}
                </li>
              ))}
            </ul>
          ) : (
            <p className="small muted">
              No role in your profile has a similar title.{" "}
              <Link href="/profile/experience">Add experience</Link> and refresh the questions.
            </p>
          )}
        </div>
      </section>

      <section className="card stack" aria-labelledby="h-checklist">
        <h2 id="h-checklist" style={{ fontSize: "1.1rem", margin: 0 }}>
          Checklist
        </h2>
        <ul
          className="stack"
          style={{ gap: 6, listStyle: "none", padding: 0 }}
          aria-label="Checklist"
        >
          {plan.tasks.map((t) => (
            <li key={t.id} className="row" style={{ gap: 8, alignItems: "center" }}>
              <input
                type="checkbox"
                id={`task-${t.id}`}
                checked={t.done}
                disabled={busy}
                onChange={(e) =>
                  void call(`${base}/tasks/${t.id}`, {
                    method: "PATCH",
                    body: { done: e.target.checked },
                  })
                }
              />
              <label
                htmlFor={`task-${t.id}`}
                style={{ flex: 1, textDecoration: t.done ? "line-through" : "none" }}
              >
                {t.label}
                {t.source === "suggested" && <span className="small muted"> · suggested</span>}
              </label>
              <button
                type="button"
                className="button button--secondary button--small"
                aria-label={`Remove task: ${t.label}`}
                disabled={busy}
                onClick={() => void call(`${base}/tasks/${t.id}`, { method: "DELETE" })}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <form className="row" onSubmit={(e) => void addTask(e)} style={{ gap: 8 }}>
          <label htmlFor="new-task" className="visually-hidden">
            New task
          </label>
          <input
            id="new-task"
            name="label"
            maxLength={300}
            placeholder="Add a task"
            style={{ flex: 1 }}
          />
          <button className="button button--small" disabled={busy}>
            Add task
          </button>
        </form>
      </section>

      <section className="stack" aria-labelledby="h-questions">
        <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
          <h2 id="h-questions" style={{ fontSize: "1.1rem", margin: 0 }}>
            Questions to prepare
          </h2>
          <button
            type="button"
            className="button button--secondary button--small"
            disabled={busy}
            onClick={() =>
              void call(
                `${base}/refresh`,
                { method: "POST" },
                "Questions refreshed from your current profile.",
              )
            }
          >
            Refresh from my profile
          </button>
        </div>
        <p className="small muted">{plan.generator_note}</p>
        {grouped.map((group) => (
          <section
            key={group.value}
            className="card stack"
            aria-labelledby={`h-cat-${group.value}`}
            style={{ gap: 8 }}
          >
            <h3 id={`h-cat-${group.value}`} style={{ fontSize: "1rem", margin: 0 }}>
              {group.label} ({group.items.length})
            </h3>
            {group.items.length === 0 ? (
              <p className="small muted">No questions in this group yet.</p>
            ) : (
              <ol className="stack" style={{ gap: 12 }}>
                {group.items.map((q) => (
                  <li key={q.id} aria-label={`Question: ${q.text.slice(0, 60)}`}>
                    <p style={{ margin: 0 }}>
                      <strong>{q.text}</strong>
                    </p>
                    <p className="small" style={{ margin: "2px 0" }}>
                      Tests: {q.competency} ·{" "}
                      {q.source === "user" ? "Your question" : "Suggested by rules"}
                    </p>
                    <details>
                      <summary className="small">Why this question</summary>
                      <p className="small">{q.rationale}</p>
                      {q.evidence.length > 0 && (
                        <ul className="small">
                          {q.evidence.map((e, i) => (
                            <li key={i}>
                              {EVIDENCE_LABELS[e.kind] ?? e.kind}: {e.label}
                            </li>
                          ))}
                        </ul>
                      )}
                    </details>
                    <div className="row" style={{ gap: 8, flexWrap: "wrap", marginTop: 4 }}>
                      <label htmlFor={`ans-${q.id}`} className="small">
                        Answer
                      </label>
                      <select
                        id={`ans-${q.id}`}
                        value={q.answer_id ?? ""}
                        disabled={busy}
                        onChange={(e) =>
                          void call(
                            `me/prep/questions/${q.id}/answer`,
                            { method: "PUT", body: { answer_id: e.target.value || null } },
                            "Answer linked.",
                          )
                        }
                      >
                        <option value="">No answer linked</option>
                        {answers.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.title}
                          </option>
                        ))}
                      </select>
                      <Link
                        className="button button--secondary button--small"
                        href={`/prep/answers/new?plan=${plan.id}&question=${q.id}`}
                      >
                        Write a STAR answer
                      </Link>
                      {q.source === "user" && (
                        <button
                          type="button"
                          className="button button--secondary button--small"
                          disabled={busy}
                          onClick={() =>
                            void call(`me/prep/questions/${q.id}`, { method: "DELETE" })
                          }
                        >
                          Remove
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>
        ))}
        <form
          className="card stack"
          onSubmit={(e) => void addQuestion(e)}
          aria-label="Add your own question"
          style={{ gap: 8 }}
        >
          <h3 style={{ fontSize: "1rem", margin: 0 }}>Add your own question</h3>
          <label htmlFor="q-text">Question</label>
          <input id="q-text" name="text" maxLength={600} />
          <label htmlFor="q-category">Group</label>
          <select id="q-category" name="category" defaultValue="behavioural">
            {CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
          <button className="button button--small" disabled={busy}>
            Add question
          </button>
        </form>
      </section>

      <form
        className="card stack"
        onSubmit={(e) => void practice(e)}
        aria-labelledby="h-practice"
        style={{ gap: 8 }}
      >
        <h2 id="h-practice" style={{ fontSize: "1.1rem", margin: 0 }}>
          Practise
        </h2>
        <p className="small muted">
          Answer questions one at a time in writing, then rate yourself against a fixed rubric.
        </p>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <label htmlFor="p-category">Questions</label>
          <select id="p-category" name="category" defaultValue="mixed">
            <option value="mixed">Mixed</option>
            {CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>
                {categoryLabel(c.value)}
              </option>
            ))}
          </select>
          <label htmlFor="p-count">How many</label>
          <select id="p-count" name="count" defaultValue="5">
            {[3, 5, 8, 10].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
          <button className="button" disabled={busy}>
            Start practice
          </button>
        </div>
      </form>

      <form
        className="card stack"
        onSubmit={(e) => void saveNotes(e)}
        aria-labelledby="h-notes"
        style={{ gap: 8 }}
      >
        <h2 id="h-notes" style={{ fontSize: "1.1rem", margin: 0 }}>
          Private notes
        </h2>
        <label htmlFor="plan-notes" className="visually-hidden">
          Private notes
        </label>
        <textarea
          id="plan-notes"
          name="notes"
          rows={4}
          maxLength={5000}
          defaultValue={plan.notes ?? ""}
        />
        <p className="small muted">Never sent to Telegram.</p>
        <button className="button button--small" disabled={busy}>
          Save notes
        </button>
      </form>

      <div className="row" style={{ gap: 8 }}>
        <button
          type="button"
          className="button button--secondary"
          disabled={busy}
          onClick={() =>
            void call(
              base,
              {
                method: "PATCH",
                body: { status: plan.status === "active" ? "archived" : "active" },
              },
              plan.status === "active" ? "Plan archived." : "Plan restored.",
            )
          }
        >
          {plan.status === "active" ? "Archive plan" : "Restore plan"}
        </button>
        <button
          type="button"
          className="button button--danger"
          disabled={busy}
          onClick={() => void remove()}
        >
          Delete plan
        </button>
      </div>
    </div>
  );
}
