import Link from "next/link";

import { HideJobs } from "@/components/HideJobs";
import { MatchList } from "@/components/MatchList";
import { Pagination } from "@/components/Pagination";
import { PlaceFilter } from "@/components/PlaceFilter";
import { Pop } from "@/components/Pop";
import { PostedWithin } from "@/components/PostedWithin";
import { RecalculateButton } from "@/components/RecalculateButton";
import { RecordVisit } from "@/components/RecordVisit";
import { EmptyState, ErrorState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { When } from "@/components/When";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import type { MatchPlace, NewMatches, PreferenceOut, RecommendationPage } from "@/lib/api/types";
import { CATEGORY_LABELS, label } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, postedWithin, type RawParams } from "@/lib/search";

export const metadata = { title: "Matches" };

/** Newly found jobs above the list. The rest are one press away and also in their place below. */
const NEW_ABOVE = 5;

const SORTS = ["score", "posted", "recent"] as const;
const CATEGORIES = ["strong", "partial", "weak", "insufficient_information"] as const;

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function MatchesPage({ searchParams }: { searchParams: Promise<RawParams> }) {
  await requireLinkedAccount("/matches", searchParams);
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
  const sort = SORTS.find((each) => each === first(raw.sort)) ?? "score";
  query.set("sort", sort);
  const categories = ([] as string[])
    .concat(raw.category ?? [])
    .filter((c) => (CATEGORIES as readonly string[]).includes(c));
  for (const category of categories) query.append("category", category);
  const minScore = Number(first(raw.min_score));
  if (Number.isInteger(minScore) && minScore >= 0 && minScore <= 100 && first(raw.min_score)) {
    query.set("min_score", String(minScore));
  }
  const within = postedWithin(raw);
  if (within) query.set("posted_within_days", String(within));
  // Values of the location filter only: a mistyped address must not lose the whole page.
  const chosen = [...new Set(([] as string[]).concat(raw.place ?? []))]
    .filter((place) => /^(?:[A-Z]{2}|[a-z_]{4,20})$/.test(place))
    .slice(0, 40);
  const cursor = first(raw.cursor);
  if (cursor && cursor.length <= 500) query.set("cursor", cursor);

  const counted = new URLSearchParams(query);
  for (const key of ["limit", "sort", "cursor"]) counted.delete(key);

  if (first(raw.view) === "new") {
    return <AllNew preferenceId={selected.id} cursor={query.get("cursor")} />;
  }
  const narrowed = categories.length + (query.has("min_score") ? 1 : 0) + (within ? 1 : 0);

  let page: RecommendationPage | null = null;
  let fresh: NewMatches | null = null;
  let error: string | null = null;
  const places: MatchPlace[] = await me
    .matchPlaces(counted)
    .then((all) => all.places)
    .catch(() => []);
  const known = new Map(places.map((place) => [place.value, place]));
  const ticked = places.length ? chosen.filter((place) => known.has(place)) : chosen;
  for (const place of ticked) query.append("place", place);
  try {
    // A list narrowed by hand shows exactly what was asked for.
    if (narrowed || ticked.length) page = await me.recommendations(query);
    else {
      const above = new URLSearchParams({
        preference_id: selected.id,
        limit: String(NEW_ABOVE),
      });
      const below = new URLSearchParams(query);
      below.set("without_new", String(NEW_ABOVE));
      [fresh, page] = await Promise.all([
        me.newMatches(above).catch(() => null),
        me.recommendations(below).catch(() => null),
      ]);
      // Without the section above, nothing may be missing below. And what is new must never
      // cost the list itself: it is asked for again without that.
      if (!page || !fresh) {
        fresh = null;
        page = await me.recommendations(query);
      }
    }
  } catch (caught) {
    error = caught instanceof ApiError ? caught.message : "Recommendations could not be loaded.";
  }
  const isFirst = !query.has("cursor");
  const news = isFirst && fresh?.since ? fresh : null;
  const saved = page?.items.length || news?.items.length ? await me.savedIds() : new Set<string>();
  const now = new Date();
  const state = page?.matching ?? selected.matching;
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
                <option value="posted">Date posted, newest first</option>
                <option value="recent">Most recently found</option>
              </select>
            </div>
          </div>
          <PostedWithin chosen={within ? String(within) : null} all="All matches" />
          <button className="button button--small" type="submit">
            Apply filters
          </button>
          {/* Matches are up to date, so on a phone this is not one of the first things to see. */}
          {state.status === "current" ? (
            <RecalculateButton preferenceId={selected.id} className="phone-only" />
          ) : null}
        </Pop>
        {places.length ? (
          <PlaceFilter
            key={[selected.id, ...ticked].join()}
            places={places}
            chosen={ticked}
            preferenceId={selected.id}
          />
        ) : (
          ticked.map((place) => <input key={place} type="hidden" name="place" value={place} />)
        )}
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

      {ticked.length ? <ChosenPlaces query={query} chosen={ticked} known={known} /> : null}
      {error ? <ErrorState message={error} /> : null}
      {fresh?.seen_through ? (
        <RecordVisit preferenceId={selected.id} seenThrough={isFirst ? fresh.seen_through : null} />
      ) : null}
      {news?.items.length ? (
        <section className="new-matches" aria-labelledby="new-matches">
          <div className="section-head">
            <h2 id="new-matches">
              Found since your last visit <span className="new-matches__count">{news.total}</span>
            </h2>
            {news.total > news.items.length ? (
              <Link href={`/matches?view=new&preference_id=${selected.id}`}>
                Show all {news.total} newly found jobs
              </Link>
            ) : null}
          </div>
          <MatchList items={news.items} saved={saved} now={now} />
        </section>
      ) : news && page?.items.length ? (
        <p className="small muted new-matches__none">
          No jobs found since your last visit (<When mid iso={news.since} />
          ).
        </p>
      ) : null}
      {page && page.items.length === 0 && !news?.items.length ? (
        <EmptyState title="No matches yet">
          <p>
            {state.status === "never_calculated"
              ? "Calculate matches to see jobs ranked for this profile."
              : ticked.length
                ? "None of your matches are in these locations. A job limited to places outside your profile is never matched, so add the locations you can work from to your profile."
                : "No open jobs match this profile and these filters. Try broadening your preferences."}
          </p>
          <Link className="button button--secondary" href={`/preferences?edit=${selected.id}`}>
            Edit preferences
          </Link>
        </EmptyState>
      ) : null}
      {page && page.items.length > 0 ? (
        <>
          {news?.items.length ? (
            <h2>
              {sort === "score"
                ? "Best matches"
                : sort === "posted"
                  ? "By date posted"
                  : "Most recently found"}
            </h2>
          ) : null}
          <MatchList items={page.items} saved={saved} now={now} />
          <Pagination
            isFirst={isFirst}
            firstHref={pageHref("/matches", query, null)}
            nextHref={page.next_cursor ? pageHref("/matches", query, page.next_cursor) : null}
          />
        </>
      ) : null}
    </HideJobs>
  );
}

/** The locations the list is narrowed to, each removable with one tap. */
function ChosenPlaces({
  query,
  chosen,
  known,
}: {
  query: URLSearchParams;
  chosen: string[];
  known: Map<string, MatchPlace>;
}) {
  const without = (gone: string[]) => {
    const rest = new URLSearchParams(query);
    rest.delete("place");
    for (const place of chosen) if (!gone.includes(place)) rest.append("place", place);
    return pageHref("/matches", rest, null);
  };
  return (
    <div className="row chosen-places">
      <ul className="chips" aria-label="Chosen locations">
        {chosen.map((place) => (
          <li key={place}>
            <Link href={without([place])}>
              <span className="visually-hidden">Remove location: </span>
              {known.get(place)?.label ?? place}
              <span aria-hidden="true"> ×</span>
            </Link>
          </li>
        ))}
      </ul>
      {chosen.length > 1 ? (
        <Link className="small" href={without(chosen)}>
          Clear all
        </Link>
      ) : null}
    </div>
  );
}

/** Every newly found job, best first. */
async function AllNew({ preferenceId, cursor }: { preferenceId: string; cursor: string | null }) {
  const query = new URLSearchParams({ preference_id: preferenceId, limit: "20" });
  if (cursor) query.set("cursor", cursor);
  let fresh: NewMatches | null = null;
  let error: string | null = null;
  try {
    fresh = await me.newMatches(query);
  } catch (caught) {
    error =
      caught instanceof ApiError ? caught.message : "The newly found jobs could not be loaded.";
  }
  const saved = fresh?.items.length ? await me.savedIds() : new Set<string>();
  const page = new URLSearchParams({ view: "new", preference_id: preferenceId });
  const all = `/matches?preference_id=${preferenceId}`;
  return (
    <HideJobs>
      <PageHead
        title="Found since your last visit"
        crumbs={[{ href: all, label: "Matches" }]}
        lede={
          fresh?.since && fresh.total ? (
            <>
              {fresh.total} {fresh.total === 1 ? "job" : "jobs"} since{" "}
              <When mid iso={fresh.since} />, best first.
            </>
          ) : undefined
        }
      />
      {error ? <ErrorState message={error} /> : null}
      {fresh?.seen_through ? (
        <RecordVisit preferenceId={preferenceId} seenThrough={cursor ? null : fresh.seen_through} />
      ) : null}
      {fresh && !fresh.items.length ? (
        <EmptyState title="Nothing newly found right now">
          <Link href={all}>See all matches</Link>
        </EmptyState>
      ) : null}
      {fresh?.items.length ? (
        <>
          <MatchList items={fresh.items} saved={saved} now={new Date()} />
          <Pagination
            isFirst={!cursor}
            firstHref={pageHref("/matches", page, null)}
            nextHref={fresh.next_cursor ? pageHref("/matches", page, fresh.next_cursor) : null}
          />
        </>
      ) : null}
    </HideJobs>
  );
}
