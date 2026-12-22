"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import type { PracticeSessionDetail } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { CRITERION_LABELS, RULES_NOTE, asNotes, categoryLabel } from "@/lib/prep";

type Rubric = { key: string; label: string; question: string; levels: string[] }[];

/** One question at a time: write, save, rate yourself, read coaching notes. */
export function PracticeRunner({ initial }: { initial: PracticeSessionDetail }) {
  const router = useRouter();
  const [session, setSession] = useState(initial);
  const firstOpen = session.responses.findIndex((r) => !r.response);
  const [index, setIndex] = useState(firstOpen === -1 ? 0 : firstOpen);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const rubric = session.rubric as unknown as Rubric;
  const current = session.responses[index];
  const done = session.status === "completed";

  async function save(form: HTMLFormElement, next: boolean) {
    if (!current) return;
    const data = new FormData(form);
    const scores: Record<string, number> = {};
    for (const c of rubric) {
      const value = data.get(`score-${c.key}`);
      if (value) scores[c.key] = Number(value);
    }
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      const updated = await api<PracticeSessionDetail>(
        `me/prep/practice/${session.id}/responses/${current.position}`,
        {
          method: "PUT",
          body: { response: String(data.get("response") ?? ""), self_scores: scores },
        },
      );
      setSession(updated);
      setSaved("Response saved.");
      if (next && index < session.responses.length - 1) setIndex(index + 1);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  async function finish() {
    setBusy(true);
    setError(null);
    try {
      setSession(
        await api<PracticeSessionDetail>(`me/prep/practice/${session.id}/complete`, {
          method: "POST",
        }),
      );
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const summary = session.summary as {
    answered: number;
    total: number;
    self_assessment: { criterion: string; label: string; average: number; rated: number }[];
    coaching_counts: Record<string, number>;
  };

  return (
    <div className="stack" style={{ gap: 16 }}>
      <p className="small">
        <Link href={session.plan_id ? `/prep/${session.plan_id}` : "/prep/practice"}>
          {session.plan_id ? "Back to the plan" : "Practice history"}
        </Link>
      </p>
      <h1 style={{ margin: 0 }}>Practice: {session.title}</h1>
      <p className="small muted" role="status" aria-live="polite">
        {session.answered} of {session.total} answered{done ? " · Finished" : ""}
      </p>
      <nav aria-label="Questions in this session">
        <ol className="tags">
          {session.responses.map((r, i) => (
            <li key={r.position}>
              <button
                type="button"
                className={`tag tag--nav${i === index ? " badge--strong" : ""}`}
                aria-current={i === index ? "step" : undefined}
                onClick={() => setIndex(i)}
              >
                {i + 1}
                {r.response ? " ✓" : ""}
              </button>
            </li>
          ))}
        </ol>
      </nav>

      {current && (
        <form
          key={current.position}
          className="card stack"
          aria-label={`Question ${index + 1} of ${session.total}`}
          style={{ gap: 10 }}
          onSubmit={(e) => {
            e.preventDefault();
            void save(e.currentTarget, true);
          }}
        >
          <p className="small muted" style={{ margin: 0 }}>
            Question {index + 1} of {session.total} · {categoryLabel(current.category)} · Tests:{" "}
            {current.competency}
          </p>
          <h2 style={{ fontSize: "1.1rem", margin: 0 }}>{current.question_text}</h2>
          <label htmlFor="practice-response">Your answer</label>
          <textarea
            id="practice-response"
            name="response"
            rows={8}
            maxLength={5000}
            defaultValue={current.response ?? ""}
            disabled={done}
          />
          <fieldset className="stack" style={{ gap: 8 }} disabled={done}>
            <legend>Rate yourself (optional)</legend>
            {rubric.map((c) => (
              <div key={c.key} role="radiogroup" aria-labelledby={`rub-${c.key}`}>
                <p id={`rub-${c.key}`} className="small" style={{ margin: 0 }}>
                  <strong>{c.label}</strong>: {c.question}
                </p>
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  {c.levels.map((level, i) => (
                    <label key={level} className="small">
                      <input
                        type="radio"
                        name={`score-${c.key}`}
                        value={i + 1}
                        defaultChecked={current.self_scores[c.key] === i + 1}
                      />{" "}
                      {i + 1} · {level}
                    </label>
                  ))}
                </div>
              </div>
            ))}
          </fieldset>
          {error && (
            <p role="alert" className="notice notice--error">
              {error}
            </p>
          )}
          {saved && <p className="notice notice--success">{saved}</p>}
          {!done && (
            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              <button className="button" disabled={busy}>
                {index < session.responses.length - 1 ? "Save and next" : "Save"}
              </button>
              {index < session.responses.length - 1 && (
                <button
                  type="button"
                  className="button button--secondary"
                  disabled={busy}
                  onClick={(e) => void save(e.currentTarget.form!, false)}
                >
                  Save without moving on
                </button>
              )}
            </div>
          )}
          {asNotes(current.feedback).length > 0 && (
            <section
              aria-label="Coaching notes for this answer"
              className="stack"
              style={{ gap: 4 }}
            >
              <h3 style={{ fontSize: "1rem", margin: 0 }}>Coaching notes</h3>
              <ul>
                {asNotes(current.feedback).map((n, i) => (
                  <li key={i}>
                    <strong>{CRITERION_LABELS[n.criterion] ?? n.criterion}:</strong> {n.message}
                  </li>
                ))}
              </ul>
              <p className="small muted">{RULES_NOTE}</p>
            </section>
          )}
        </form>
      )}

      {!done ? (
        <button
          type="button"
          className="button button--secondary"
          disabled={busy}
          onClick={() => void finish()}
        >
          Finish session
        </button>
      ) : (
        <section className="card stack" aria-labelledby="h-summary" style={{ gap: 6 }}>
          <h2 id="h-summary" style={{ fontSize: "1.1rem", margin: 0 }}>
            Session summary
          </h2>
          <p>
            You answered {summary.answered} of {summary.total} questions.
          </p>
          {summary.self_assessment.length > 0 ? (
            <>
              <p className="small">Your own ratings, lowest first (1–4):</p>
              <ul aria-label="Your ratings">
                {summary.self_assessment.map((a) => (
                  <li key={a.criterion}>
                    {a.label}: {a.average} (rated on {a.rated} answer{a.rated === 1 ? "" : "s"})
                  </li>
                ))}
              </ul>
              <p className="small">
                Focus next on <strong>{summary.self_assessment[0]?.label.toLowerCase()}</strong>.
              </p>
            </>
          ) : (
            <p className="small muted">You did not rate any answers in this session.</p>
          )}
          {Object.keys(summary.coaching_counts).length > 0 && (
            <p className="small">
              Coaching notes to look at:{" "}
              {Object.entries(summary.coaching_counts)
                .map(([k, v]) => `${CRITERION_LABELS[k] ?? k} (${v})`)
                .join(", ")}
            </p>
          )}
          <p className="small muted">
            SCREED does not score you. These figures are your own ratings against the rubric.
          </p>
        </section>
      )}
    </div>
  );
}
