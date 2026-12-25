import Link from "next/link";

import { HideableJob, HideJobButton, HideJobs } from "@/components/HideJobs";
import { JobCard } from "@/components/JobCard";
import { Explanation, MatchBadge } from "@/components/MatchPanel";
import { Pagination } from "@/components/Pagination";
import { Pop } from "@/components/Pop";
import { RecalculateButton } from "@/components/RecalculateButton";
import { SaveJobButton } from "@/components/SaveJobButton";
import { EmptyState, ErrorState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { When } from "@/components/When";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import type { PreferenceOut, RecommendationPage } from "@/lib/api/types";
import { CATEGORY_LABELS, label } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, type RawParams } from "@/lib/search";

export const metadata = { title: "Matches" };

const CATEGORIES = ["strong", "partial", "weak", "insufficient_information"] as const;

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function MatchesPage({ searchParams }: { searchParams: Promise<RawParams> }) {
  await requireLinkedAccount("/matches");
  const raw = await searchParams;
  const preferences = await me.preferences();
  if (!preferences.length) {
    return (
      <>
        <PageHead title="Matches" />
        <EmptyState title="Tell SCREED what you are looking for">
          <p>
            Create a preference profile and SCREED will rank open jobs against it and explain every
            match.
          </p>
          <Link className="button" href="/preferences">
            Create a preference profile
          </Link>
        </EmptyState>
      </>
    );
  }
  const selected: PreferenceOut =
    preferences.find((p) => p.id === first(raw.preference_id)) ??
    preferences.find((p) => p.is_default) ??
    preferences[0]!;

  const query = new URLSearchParams({ preference_id: selected.id, limit: "20" });
  const sort = first(raw.sort) === "recent" ? "recent" : "score";
  query.set("sort", sort);
  const categories = ([] as string[])
    .concat(raw.category ?? [])
    .filter((c) => (CATEGORIES as readonly string[]).includes(c));
  for (const category of categories) query.append("category", category);
  const minScore = Number(first(raw.min_score));
  if (Number.isInteger(minScore) && minScore >= 0 && minScore <= 100 && first(raw.min_score)) {
    query.set("min_score", String(minScore));
  }
  const cursor = first(raw.cursor);
  if (cursor && cursor.length <= 500) query.set("cursor", cursor);

  let page: RecommendationPage | null = null;
  let error: string | null = null;
  try {
    page = await me.recommendations(query);
  } catch (caught) {
    error = caught instanceof ApiError ? caught.message : "Recommendations could not be loaded.";
  }
  const saved = page?.items.length ? await me.savedIds() : new Set<string>();
  const now = new Date();
  const state = page?.matching ?? selected.matching;
  const narrowed = categories.length + (query.has("min_score") ? 1 : 0);
  return (
    <HideJobs>
      <PageHead
        title="Matches"
        lede={
          state.status === "current" ? (
            <span className="phone-hide">
              Open jobs ranked against your preferences, best first.
            </span>
          ) : state.status === "stale" ? (
            "Your matches are out of date."
          ) : state.status === "inactive" ? (
            "This profile is inactive."
          ) : (
            "Matches have not been calculated yet."
          )
        }
        actions={
          state.status !== "inactive" ? (
            <RecalculateButton
              preferenceId={selected.id}
              className={state.status === "current" ? "phone-hide" : undefined}
            />
          ) : null
        }
      />
      <form method="get" action="/matches" className="toolbar-line" aria-label="Filter matches">
        <div className={`field field--inline ${preferences.length > 1 ? "" : "phone-hide"}`.trim()}>
          <label htmlFor="preference_id">Ranked for</label>
          <select id="preference_id" name="preference_id" defaultValue={selected.id}>
            {preferences.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.is_default ? " (default)" : ""}
                {!p.is_active ? " (inactive)" : ""}
              </option>
            ))}
          </select>
        </div>
        <Pop label={narrowed ? `Filters (${narrowed})` : "Filters"} active={narrowed > 0}>
          <fieldset>
            <legend>Match category</legend>
            <div className="checks">
              {CATEGORIES.map((category) => (
                <label key={category}>
                  <input
                    type="checkbox"
                    name="category"
                    value={category}
                    defaultChecked={categories.includes(category)}
                  />
                  {label(CATEGORY_LABELS, category)}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="grid-2 grid-2--even">
            <div className="field">
              <label htmlFor="min_score">Minimum score</label>
              <input
                id="min_score"
                name="min_score"
                type="number"
                min={0}
                max={100}
                defaultValue={query.get("min_score") ?? ""}
              />
            </div>
            <div className="field">
              <label htmlFor="sort">Sort by</label>
              <select id="sort" name="sort" defaultValue={sort}>
                <option value="score">Best match</option>
                <option value="recent">Most recent</option>
              </select>
            </div>
          </div>
          <button className="button button--small" type="submit">
            Apply filters
          </button>
          {/* Matches are up to date, so on a phone this is not one of the first things to see. */}
          {state.status === "current" ? (
            <RecalculateButton preferenceId={selected.id} className="phone-only" />
          ) : null}
        </Pop>
        {preferences.length > 1 ? (
          <button className="button button--secondary button--small" type="submit">
            Show
          </button>
        ) : null}
        <p className="muted small toolbar-line__end">
          {state.computed_at ? (
            <>
              Calculated <When mid iso={state.computed_at} />
            </>
          ) : null}
        </p>
      </form>

      {error ? <ErrorState message={error} /> : null}
      {page && page.items.length === 0 ? (
        <EmptyState title="No matches yet">
          <p>
            {state.status === "never_calculated"
              ? "Calculate matches to see jobs ranked for this profile."
              : "No open jobs match this profile and these filters. Try broadening your preferences."}
          </p>
          <Link href="/preferences">Edit preferences</Link>
        </EmptyState>
      ) : null}
      {page && page.items.length > 0 ? (
        <>
          <ul className="list-plain job-list">
            {page.items.map((match) => (
              <HideableJob key={match.job.id} id={match.job.id}>
                <JobCard
                  job={match.job}
                  now={now}
                  actions={
                    <>
                      <SaveJobButton
                        jobId={match.job.id}
                        initiallySaved={saved.has(match.job.id)}
                      />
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
          <Pagination
            isFirst={!query.has("cursor")}
            firstHref={pageHref("/matches", query, null)}
            nextHref={page.next_cursor ? pageHref("/matches", query, page.next_cursor) : null}
          />
        </>
      ) : null}
    </HideJobs>
  );
}
