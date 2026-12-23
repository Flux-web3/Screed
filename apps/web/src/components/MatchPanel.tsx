import type { MatchDetail } from "@/lib/api/types";
import { CATEGORY_LABELS, label } from "@/lib/format";

import { HexProgress, Tick } from "./ui";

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

/** Score and category together: the number is never shown without its meaning. */
export function MatchBadge({
  score,
  category,
  size = 52,
}: {
  score: number;
  category: string | null | undefined;
  size?: number;
}) {
  const tone =
    category === "strong"
      ? "badge--strong"
      : category === "partial"
        ? "badge--partial"
        : "badge--closed";
  return (
    <span className="match-line">
      <HexProgress value={score} label={`Match score ${score} out of 100`} size={size} />
      <span className={`badge ${tone}`}>{label(CATEGORY_LABELS, category)}</span>
    </span>
  );
}

/** The matching engine's own explanation for the signed-in user's default profile. */
export function MatchPanel({ match }: { match: MatchDetail }) {
  const evaluation = match.evaluation as Evaluation;
  const score = evaluation.score ?? match.stored?.score;
  const category = evaluation.category ?? match.stored?.category;
  return (
    <section className="panel" aria-labelledby="match-title">
      <h2 id="match-title">Your match</h2>
      {score === undefined ? (
        <p className="badge">{label(CATEGORY_LABELS, category)}</p>
      ) : (
        <MatchBadge score={score} category={category} size={76} />
      )}
      {evaluation.summary ? <p className="small">{evaluation.summary}</p> : null}
      <Explanation evaluation={evaluation} />
    </section>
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
