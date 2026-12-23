import type { MatchDetail } from "@/lib/api/types";
import { CATEGORY_LABELS, label } from "@/lib/format";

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

/** The matching engine's own explanation for the signed-in user's default profile. */
export function MatchPanel({ match }: { match: MatchDetail }) {
  const evaluation = match.evaluation as Evaluation;
  return (
    <section className="card" aria-labelledby="match-title">
      <h2 id="match-title">Your match</h2>
      <p>
        <span className="score">{evaluation.score ?? match.stored?.score ?? "—"}/100</span>{" "}
        <span className="badge">
          {label(CATEGORY_LABELS, evaluation.category ?? match.stored?.category)}
        </span>
      </p>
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
  return (
    <>
      {groups.map(([title, items]) =>
        items && items.length ? (
          <div key={title}>
            <h3 className="small" style={{ marginBottom: 4 }}>
              {title}
            </h3>
            <ul className="small" style={{ marginTop: 0 }}>
              {items.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
    </>
  );
}
