import Link from "next/link";

import type { MatchDetail } from "@/lib/api/types";
import { CATEGORY_LABELS, label } from "@/lib/format";

import { Score, Tick } from "./ui";

type Evaluation = {
  score?: number;
  category?: string;
  summary?: string;
  matched?: string[];
  partially_matched?: string[];
  unmatched?: string[];
  missing_information?: string[];
  hard_constraints_failed?: { code: string; message: string }[];
  notes?: string[];
};

/**
 * Score and category together: the number is never shown without its meaning. The
 * hexagon's outline is the score itself, out of 100.
 */
export function MatchBadge({
  score,
  category,
  large = false,
}: {
  score: number;
  category: string | null | undefined;
  large?: boolean;
}) {
  return (
    <Score
      label="Match score"
      value={score}
      text={label(CATEGORY_LABELS, category)}
      tone={category}
      large={large}
    />
  );
}

/** The matching engine's own explanation for the signed-in user's default profile. */
export function MatchPanel({ match }: { match: MatchDetail }) {
  const evaluation = match.evaluation as Evaluation;
  const score = evaluation.score ?? match.stored?.score;
  const category = evaluation.category ?? match.stored?.category;
  return (
    <section className="panel" aria-labelledby="match-title">
      <h2 id="match-title">Why it matches</h2>
      {score === undefined ? (
        <p className="badge">{label(CATEGORY_LABELS, category)}</p>
      ) : (
        <MatchBadge score={score} category={category} large />
      )}
      {evaluation.summary ? <p className="small">{evaluation.summary}</p> : null}
      <Explanation evaluation={evaluation} />
      {match.education ? <Education fit={match.education} /> : null}
    </section>
  );
}

/** Beside the score, not in it: SCREED does not know how strict the employer is. */
function Education({ fit }: { fit: NonNullable<MatchDetail["education"]> }) {
  const tick = {
    met: ["done", "✓"],
    not_met: ["missing", "!"],
    unknown: ["missing", "?"],
  } as const;
  const [status, mark] = tick[fit.status];
  return (
    <div className="explain">
      <div>
        <h3>Education (not part of the score)</h3>
        <ul>
          <li className="with-tick">
            <Tick status={status}>{mark}</Tick>
            <span>
              {fit.asks}. {fit.message}.<span className="muted"> In the advert: “{fit.quote}”</span>
              {fit.status === "unknown" ? (
                <>
                  {" "}
                  <Link href="/profile">Add your education</Link>
                </>
              ) : null}
            </span>
          </li>
        </ul>
      </div>
    </div>
  );
}

export function Explanation({ evaluation }: { evaluation: Evaluation }) {
  const groups: [string, string[] | undefined][] = [
    ["Matched", evaluation.matched],
    ["Partly matched", evaluation.partially_matched],
    ["Not matched", evaluation.unmatched],
    ["Unknown (the listing does not say)", evaluation.missing_information],
    ["Requirements not met", evaluation.hard_constraints_failed?.map((f) => f.message)],
    ["Good to know", evaluation.notes],
  ];
  const ticks: Record<string, [string, string]> = {
    Matched: ["done", "✓"],
    "Partly matched": ["partial", "◐"],
    "Requirements not met": ["missing", "!"],
  };
  return (
    <div className="explain">
      {groups.map(([title, items]) => {
        const [status, mark] = ticks[title] ?? ["missing", title === "Not matched" ? "–" : "?"];
        return items && items.length ? (
          <div key={title}>
            <h3>{title}</h3>
            <ul>
              {items.map((item) => (
                <li key={item} className="with-tick">
                  <Tick status={status}>{mark}</Tick>
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null;
      })}
    </div>
  );
}
