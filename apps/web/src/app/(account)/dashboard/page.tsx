import Link from "next/link";

import { JobCard } from "@/components/JobCard";
import { Explanation } from "@/components/MatchPanel";
import { Pagination } from "@/components/Pagination";
import { RecalculateButton } from "@/components/RecalculateButton";
import { SaveJobButton } from "@/components/SaveJobButton";
import { EmptyState, ErrorState } from "@/components/States";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import type { PreferenceOut, RecommendationPage } from "@/lib/api/types";
import { CATEGORY_LABELS, formatDateTime, label } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, type RawParams } from "@/lib/search";

export const metadata = { title: "Recommendations" };

const CATEGORIES = ["strong", "partial", "weak", "insufficient_information"] as const;

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function DashboardPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/dashboard");
  const raw = await searchParams;
  const preferences = await me.preferences();
  if (!preferences.length) {
    return (
      <>
        <h1>Recommendations</h1>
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
  const now = new Date();
  const state = page?.matching ?? selected.matching;
  return (
    <>
      <h1>Recommendations</h1>
      <form method="get" action="/dashboard" className="card" aria-label="Filter recommendations">
        <div className="grid-2">
          <div className="field">
            <label htmlFor="preference_id">Preference profile</label>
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
          <div className="field">
            <label htmlFor="sort">Sort by</label>
            <select id="sort" name="sort" defaultValue={sort}>
              <option value="score">Best match</option>
              <option value="recent">Most recent</option>
            </select>
          </div>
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
        </div>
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
        <button className="button button--small" type="submit">
          Apply
        </button>
      </form>

      <div className="row" style={{ margin: "16px 0" }}>
        <p className="muted" style={{ margin: 0 }}>
          {state.status === "current"
            ? `Matches are up to date${state.computed_at ? ` (calculated ${formatDateTime(state.computed_at)})` : ""}.`
            : state.status === "stale"
              ? "Your matches are out of date."
              : state.status === "inactive"
                ? "This profile is inactive."
                : "Matches have not been calculated yet."}
        </p>
        {state.status !== "inactive" ? <RecalculateButton preferenceId={selected.id} /> : null}
      </div>

      {error ? <ErrorState message={error} /> : null}
      {page && page.items.length === 0 ? (
        <EmptyState title="No recommendations yet">
          <p>
            {state.status === "never_calculated"
              ? "Calculate matches to see jobs ranked for this profile."
              : "No open jobs match this profile and these filters. Try broadening your preferences."}
          </p>
          <Link href={`/preferences`}>Edit preferences</Link>
        </EmptyState>
      ) : null}
      {page && page.items.length > 0 ? (
        <>
          <ul className="list-plain job-list">
            {page.items.map((match) => (
              <li key={match.job.id}>
                <JobCard job={match.job} now={now}>
                  <div className="row" style={{ marginTop: 8 }}>
                    <span className="score">{match.score}/100</span>
                    <span className={`badge ${match.category === "strong" ? "badge--strong" : ""}`}>
                      {label(CATEGORY_LABELS, match.category)}
                    </span>
                    {match.previous_score != null && match.previous_score !== match.score ? (
                      <span className="small muted">was {match.previous_score}</span>
                    ) : null}
                  </div>
                  <details style={{ marginTop: 8 }}>
                    <summary>Why this match?</summary>
                    <p className="small">{match.summary}</p>
                    <Explanation
                      evaluation={{
                        matched: match.matched,
                        unmatched: match.unmatched,
                        missing_information: match.missing_information,
                      }}
                    />
                  </details>
                  <div style={{ marginTop: 8 }}>
                    <SaveJobButton jobId={match.job.id} initiallySaved={false} />
                  </div>
                </JobCard>
              </li>
            ))}
          </ul>
          <Pagination
            isFirst={!query.has("cursor")}
            firstHref={pageHref("/dashboard", query, null)}
            nextHref={page.next_cursor ? pageHref("/dashboard", query, page.next_cursor) : null}
          />
        </>
      ) : null}
    </>
  );
}
