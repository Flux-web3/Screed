import type { MatchSummary } from "@/lib/api/types";

import { HideableJob, HideJobButton } from "./HideJobs";
import { JobCard } from "./JobCard";
import { Explanation, MatchBadge } from "./MatchPanel";
import { SaveJobButton } from "./SaveJobButton";

/** Matches as cards the user can save or clear. Goes inside `HideJobs`. */
export function MatchList({
  items,
  saved,
  now,
}: {
  items: MatchSummary[];
  saved: ReadonlySet<string>;
  now: Date;
}) {
  return (
    <ul className="list-plain job-list">
      {items.map((match) => (
        <HideableJob key={match.job.id} id={match.job.id}>
          <JobCard
            job={match.job}
            now={now}
            actions={
              <>
                <SaveJobButton jobId={match.job.id} initiallySaved={saved.has(match.job.id)} />
                <HideJobButton jobId={match.job.id} title={match.job.title} />
              </>
            }
            match={
              <>
                <MatchBadge score={match.score} category={match.category} />
                {match.previous_score != null && match.previous_score !== match.score ? (
                  <span className="small muted">was {match.previous_score}</span>
                ) : null}
              </>
            }
          >
            {match.matched.length ? (
              <p className="small job-card__why">{match.matched.slice(0, 2).join(" · ")}</p>
            ) : null}
            <details>
              <summary>Why this match?</summary>
              <div className="stack">
                <p className="small">{match.summary}</p>
                <Explanation
                  evaluation={{
                    matched: match.matched,
                    unmatched: match.unmatched,
                    missing_information: match.missing_information,
                  }}
                />
              </div>
            </details>
          </JobCard>
        </HideableJob>
      ))}
    </ul>
  );
}
