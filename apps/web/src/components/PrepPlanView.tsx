"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { PracticeSessionDetail, PrepPlanDetail, StarAnswer } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { formatDate } from "@/lib/format";
import { CATEGORIES, EVIDENCE_LABELS, SKILL_STATUS, progressText } from "@/lib/prep";

import { Fold } from "./Fold";
import { PracticeOptions } from "./PracticeStart";
import { PageHead, Tick, Track } from "./ui";
import { When } from "./When";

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

  const { tasks_done, tasks_total, answered, questions, practice_sessions } = plan.progress;
  const stages = [
    { href: "#h-role", label: "Know the role", done: null },
    {
      href: "#h-checklist",
      label: "Checklist",
      done: tasks_total > 0 && tasks_done >= tasks_total,
    },
    { href: "#h-questions", label: "Answers", done: questions > 0 && answered >= questions },
    { href: "#h-practice", label: "Practise", done: practice_sessions > 0 },
  ];
  const nextStage = stages.findIndex((stage) => stage.done === false);

  return (
    <div className="stack stack--loose">
      <header className="stack">
        <PageHead
          title={plan.title}
          crumbs={[{ href: "/prep", label: "Interview preparation" }]}
          lede={
            <>
              {plan.interview ? (
                <>
                  Interview <When mid iso={plan.interview.scheduled_at} />.{" "}
                </>
              ) : null}
              {/* The plan's own title usually names the role already. */}
              {plan.title.includes(plan.job_title) ? null : `For ${plan.job_title}. `}
              {plan.status === "archived" ? "Archived." : null}
            </>
          }
          actions={
            <>
              {plan.application_id && (
                <Link
                  className="button button--secondary"
                  href={`/applications/${plan.application_id}`}
                >
                  Open application
                </Link>
              )}
              {plan.job_id && (
                <Link className="button button--secondary" href={`/jobs/${plan.job_id}`}>
                  Open job
                </Link>
              )}
            </>
          }
        />
        <div className="prep-progress">
          <div role="group" aria-label="Checklist progress" className="stack stack--tight">
            <Track value={tasks_done} max={tasks_total} />
            <p className="small">
              <b>{progressText(plan.progress)}</b>
              <span className="muted">
                , {answered} of {questions} questions with an answer, {practice_sessions} practice
                session{practice_sessions === 1 ? "" : "s"}
              </span>
            </p>
          </div>
          <ol className="prep-stages" aria-label="Preparation stages">
            {stages.map((stage, index) => (
              <li key={stage.href} aria-current={index === nextStage ? "step" : undefined}>
                <a href={stage.href}>
                  <Tick status={stage.done ? "done" : "todo"}>{stage.done ? "✓" : index + 1}</Tick>
                  {stage.label}
                  {stage.done ? <span className="visually-hidden"> (done)</span> : null}
                </a>
              </li>
            ))}
          </ol>
        </div>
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

      <div className="split">
        <div className="stack">
          <section className="panel" aria-labelledby="h-checklist">
            <h2 id="h-checklist">Checklist</h2>
            <ul className="checklist" aria-label="Checklist">
              {plan.tasks.map((t) => (
                <li key={t.id} className="task" data-done={t.done}>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={t.done}
                      disabled={busy}
                      onChange={(e) =>
                        void call(`${base}/tasks/${t.id}`, {
                          method: "PATCH",
                          body: { done: e.target.checked },
                        })
                      }
                    />
                    <span>
                      <span className="task__label">{t.label}</span>
                      {t.source === "suggested" && <span className="small muted"> suggested</span>}
                    </span>
                  </label>
                  <button
                    type="button"
                    className="button button--ghost button--small"
                    aria-label={`Remove task: ${t.label}`}
                    disabled={busy}
                    onClick={() => void call(`${base}/tasks/${t.id}`, { method: "DELETE" })}
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
            <form className="row" onSubmit={(e) => void addTask(e)}>
              <label htmlFor="new-task" className="visually-hidden">
                New task
              </label>
              <input
                id="new-task"
                className="grow"
                name="label"
                maxLength={300}
                placeholder="Add a task"
              />
              <button className="button button--secondary" disabled={busy}>
                Add task
              </button>
            </form>
          </section>

          <section className="panel" aria-labelledby="h-questions">
            <Fold
              id="h-questions"
              title="Questions to prepare"
              hint={`${answered} of ${questions} answered`}
              action={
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
              }
            >
              <p className="small muted">{plan.generator_note}</p>
              {grouped
                .filter((group) => group.items.length > 0)
                .map((group) => (
                  <section key={group.value} aria-labelledby={`h-cat-${group.value}`}>
                    <h3 id={`h-cat-${group.value}`} className="qgroup">
                      {group.label} <span className="muted num">({group.items.length})</span>
                    </h3>
                    <ol className="qlist">
                      {group.items.map((q) => (
                        <li key={q.id} aria-label={`Question: ${q.text.slice(0, 60)}`}>
                          <div className="with-tick">
                            <Tick status={q.answer_id ? "done" : "todo"} />
                            <div>
                              <strong>{q.text}</strong>
                              <p className="small muted">
                                Tests: {q.competency}.{" "}
                                <span>
                                  {q.source === "user" ? "Your question" : "Suggested by rules"}
                                </span>
                              </p>
                            </div>
                          </div>
                          <div className="qlist__body">
                            <details>
                              <summary>Why this question</summary>
                              <div className="stack stack--tight small">
                                <p>{q.rationale}</p>
                                {q.evidence.length > 0 && (
                                  <ul>
                                    {q.evidence.map((e, i) => (
                                      <li key={i}>
                                        {EVIDENCE_LABELS[e.kind] ?? e.kind}: {e.label}
                                      </li>
                                    ))}
                                  </ul>
                                )}
                              </div>
                            </details>
                            <div className="row row--end">
                              <div className="field">
                                <label htmlFor={`ans-${q.id}`}>Answer</label>
                                <select
                                  id={`ans-${q.id}`}
                                  value={q.answer_id ?? ""}
                                  disabled={busy}
                                  onChange={(e) =>
                                    void call(
                                      `me/prep/questions/${q.id}/answer`,
                                      {
                                        method: "PUT",
                                        body: { answer_id: e.target.value || null },
                                      },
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
                              </div>
                              <Link
                                className="button button--secondary"
                                href={`/prep/answers/new?plan=${plan.id}&question=${q.id}`}
                              >
                                Write a STAR answer
                              </Link>
                              {q.source === "user" && (
                                <button
                                  type="button"
                                  className="button button--ghost"
                                  disabled={busy}
                                  onClick={() =>
                                    void call(`me/prep/questions/${q.id}`, { method: "DELETE" })
                                  }
                                >
                                  Remove
                                </button>
                              )}
                            </div>
                          </div>
                        </li>
                      ))}
                    </ol>
                  </section>
                ))}
              <details>
                <summary>Add your own question</summary>
                <form
                  className="form"
                  onSubmit={(e) => void addQuestion(e)}
                  aria-label="Add your own question"
                >
                  <div className="field">
                    <label htmlFor="q-text">Question</label>
                    <input id="q-text" name="text" maxLength={600} />
                  </div>
                  <div className="field">
                    <label htmlFor="q-category">Group</label>
                    <select id="q-category" name="category" defaultValue="behavioural">
                      {CATEGORIES.map((c) => (
                        <option key={c.value} value={c.value}>
                          {c.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <button className="button button--secondary tag--fit" disabled={busy}>
                    Add question
                  </button>
                </form>
              </details>
            </Fold>
          </section>
        </div>

        <div className="stack">
          <section className="panel" aria-labelledby="h-role">
            <Fold id="h-role" title="The role and your evidence">
              {!plan.job_id && (
                <p className="small muted">
                  This plan is for an application without a SCREED listing, so there are no listed
                  requirements. Add your own questions and tasks.
                </p>
              )}
              {plan.skills.length > 0 && (
                <div className="stack stack--tight">
                  <h3>Skills in the listing</h3>
                  <ul className="explain" aria-label="Skills in the listing">
                    {plan.skills.map((s) => (
                      <li key={s.skill} className="with-tick small">
                        <Tick status={s.status === "missing" ? "todo" : s.status}>
                          {s.status === "confirmed" ? "✓" : s.status === "unconfirmed" ? "?" : ""}
                        </Tick>
                        <div>
                          <strong>{s.skill}</strong>
                          <p className="muted">
                            {SKILL_STATUS[s.status]}
                            {s.evidence.length > 0
                              ? `: ${s.evidence
                                  .slice(0, 2)
                                  .map((e) => String((e as { label?: string }).label ?? ""))
                                  .join("; ")}`
                              : ""}
                          </p>
                        </div>
                      </li>
                    ))}
                  </ul>
                  <p className="small muted">
                    “Not in your profile” means your profile does not show it yet. It is not an
                    assessment of whether you are qualified.
                  </p>
                </div>
              )}
              {(req.responsibilities?.length ?? 0) > 0 && (
                <div className="stack stack--tight">
                  <h3>Key responsibilities</h3>
                  <ul className="small">
                    {req.responsibilities!.slice(0, 8).map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
              {(req.required?.length ?? 0) > 0 && (
                <div className="stack stack--tight">
                  <h3>Required</h3>
                  <ul className="small">
                    {req.required!.slice(0, 8).map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
              <div>
                <h3>Relevant experience in your profile</h3>
                {plan.related_experience.length ? (
                  <ul className="small">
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
                    <Link href="/profile/experience">Add experience</Link> and refresh the
                    questions.
                  </p>
                )}
              </div>
              <p className="small muted">
                Prepared against{" "}
                {plan.profile_version ? `profile version ${plan.profile_version}` : "your profile"}
                {req.captured_at ? ` and the listing as of ${formatDate(req.captured_at)}` : ""}.
                Private to you.
              </p>
            </Fold>
          </section>

          <form
            className="panel form"
            onSubmit={(e) => void practice(e)}
            aria-labelledby="h-practice"
          >
            <div>
              <h2 id="h-practice">Practise</h2>
              <p className="small muted">
                Answer questions one at a time in writing, then rate yourself against a fixed
                rubric.
              </p>
            </div>
            <PracticeOptions prefix="p" />
            <button className="button" disabled={busy}>
              Start practice
            </button>
          </form>

          <form
            className="panel form"
            onSubmit={(e) => void saveNotes(e)}
            aria-labelledby="h-notes"
          >
            <Fold id="h-notes" title="Private notes">
              <div className="field">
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
                <span className="hint">Never sent to Telegram.</span>
              </div>
              <button className="button button--secondary tag--fit" disabled={busy}>
                Save notes
              </button>
            </Fold>
          </form>

          <div className="row">
            <button
              type="button"
              className="button button--secondary button--small"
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
              className="button button--danger button--small"
              disabled={busy}
              onClick={() => void remove()}
            >
              Delete plan
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
