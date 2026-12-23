"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { PracticeSessionDetail } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { CRITERION_LABELS, RULES_NOTE, asNotes, categoryLabel } from "@/lib/prep";

import { Meter, PageHead } from "./ui";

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
    <div className="narrow stack">
      <PageHead
        title={`Practice: ${session.title}`}
        crumbs={[
          session.plan_id
            ? { href: `/prep/${session.plan_id}`, label: "The plan" }
            : { href: "/prep/practice", label: "Practice" },
        ]}
      />
      <div className="stack stack--tight">
        <Meter
          label="Questions answered"
          value={session.answered}
          max={session.total}
          text={`${session.answered} of ${session.total}`}
          hideLabel
        />
        <p className="small muted" role="status" aria-live="polite">
          {session.answered} of {session.total} answered{done ? ". Finished" : ""}
        </p>
        <nav aria-label="Questions in this session">
          <ol className="qnav">
            {session.responses.map((r, i) => (
              <li key={r.position}>
                <button
                  type="button"
                  aria-current={i === index ? "step" : undefined}
                  data-done={Boolean(r.response)}
                  onClick={() => setIndex(i)}
                >
                  <span className="visually-hidden">Question </span>
                  {i + 1}
                  {r.response ? (
                    <>
                      <span aria-hidden="true"> ✓</span>
                      <span className="visually-hidden"> (answered)</span>
                    </>
                  ) : null}
                </button>
              </li>
            ))}
          </ol>
        </nav>
      </div>

      {current && (
        <form
          key={current.position}
          className="panel form"
          aria-label={`Question ${index + 1} of ${session.total}`}
          onSubmit={(e) => {
            e.preventDefault();
            void save(e.currentTarget, true);
          }}
        >
          <div>
            <p className="small muted">
              Question {index + 1} of {session.total}, {categoryLabel(current.category)}. Tests:{" "}
              {current.competency}
            </p>
            <h2 className="practice-question">{current.question_text}</h2>
          </div>
          <div className="field">
            <label htmlFor="practice-response">Your answer</label>
            <textarea
              id="practice-response"
              name="response"
              rows={8}
              maxLength={5000}
              defaultValue={current.response ?? ""}
              disabled={done}
            />
          </div>
          <details open={Object.keys(current.self_scores).length > 0}>
            <summary>Rate yourself (optional)</summary>
            <fieldset className="stack" disabled={done}>
              <legend className="visually-hidden">Rate yourself (optional)</legend>
              {rubric.map((c) => (
                <div
                  key={c.key}
                  role="radiogroup"
                  aria-labelledby={`rub-${c.key}`}
                  className="stack stack--tight"
                >
                  <p id={`rub-${c.key}`} className="small">
                    <strong>{c.label}</strong>: {c.question}
                  </p>
                  <div className="scale small">
                    {c.levels.map((level, i) => (
                      <label key={level}>
                        <input
                          type="radio"
                          name={`score-${c.key}`}
                          value={i + 1}
                          defaultChecked={current.self_scores[c.key] === i + 1}
                        />
                        <span>
                          <b className="num">{i + 1}</b> {level}
                        </span>
                      </label>
                    ))}
                  </div>
                </div>
              ))}
            </fieldset>
          </details>
          {error && (
            <p role="alert" className="notice notice--error">
              {error}
            </p>
          )}
          {!done && (
            <div className="form__actions">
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
              {saved && <span className="saved-note">{saved}</span>}
            </div>
          )}
          {asNotes(current.feedback).length > 0 && (
            <section aria-label="Coaching notes for this answer" className="stack stack--tight">
              <h3>Coaching notes</h3>
              <ul className="small">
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
          className="button button--secondary tag--fit"
          disabled={busy}
          onClick={() => void finish()}
        >
          Finish session
        </button>
      ) : (
        <section className="panel" aria-labelledby="h-summary">
          <h2 id="h-summary">Session summary</h2>
          <p>
            You answered {summary.answered} of {summary.total} questions.
          </p>
          {summary.self_assessment.length > 0 ? (
            <>
              <h3>Your own ratings, lowest first</h3>
              <ul className="stack stack--tight list-plain" aria-label="Your ratings">
                {summary.self_assessment.map((a) => (
                  <li key={a.criterion}>
                    <Meter
                      label={a.label}
                      value={a.average}
                      max={4}
                      text={`${a.average} of 4, rated on ${a.rated} answer${a.rated === 1 ? "" : "s"}`}
                    />
                  </li>
                ))}
              </ul>
              <p>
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
