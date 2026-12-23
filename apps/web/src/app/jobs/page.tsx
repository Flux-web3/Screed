import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { JobCard } from "@/components/JobCard";
import { Pagination } from "@/components/Pagination";
import { SaveSearchButton } from "@/components/SaveSearchButton";
import { ActiveFilters, SearchFilters, SearchHead } from "@/components/SearchFilters";
import { EmptyState, ErrorState, LoadingList } from "@/components/States";
import { Meter, PageHead } from "@/components/ui";
import { me, searchJobs, sessionToken } from "@/lib/api/server";
import { ApiError } from "@/lib/api/errors";
import type { JobPage } from "@/lib/api/types";
import type { FitCounts } from "@/lib/profile";
import { hasFilters, jobQuery, pageHref, savedSearchQuery, type RawParams } from "@/lib/search";

type Props = { searchParams: Promise<RawParams> };

export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const query = jobQuery(await searchParams);
  const q = query.get("q");
  return {
    title: q ? `Jobs matching “${q}”` : "Find jobs",
    alternates: { canonical: "/jobs" },
    // Filtered and paginated result pages are not indexed separately.
    robots: hasFilters(query) || query.has("cursor") ? { index: false, follow: true } : undefined,
  };
}

function FitLine({ counts }: { counts?: FitCounts[string] }) {
  if (!counts || counts.total === 0 || counts.confirmed + counts.unconfirmed === 0) return null;
  const text = `Your profile shows ${counts.confirmed} of ${counts.total} listed skills${
    counts.unconfirmed ? ` (+${counts.unconfirmed} unconfirmed)` : ""
  }`;
  return (
    <div className="fit-line">
      <Meter
        label="Listed skills in your profile"
        value={counts.confirmed}
        max={counts.total}
        text={text}
        hideLabel
      />
      <p className="small muted">{text}</p>
    </div>
  );
}

export default async function JobsPage({ searchParams }: Props) {
  const query = jobQuery(await searchParams);
  return (
    <>
      <PageHead
        title="Find jobs"
        lede="Open jobs from approved sources. Every listing links to the original posting."
      />
      <SearchHead key={`head-${query}`} query={query} />
      <div className="split split--start">
        <aside aria-label="Filters">
          <SearchFilters key={`filters-${query}`} query={query} />
        </aside>
        <section aria-labelledby="results-title" className="stack">
          <h2 id="results-title" className="visually-hidden">
            Results
          </h2>
          <ActiveFilters query={query} />
          <Suspense key={query.toString()} fallback={<LoadingList label="Loading jobs" />}>
            <Results query={query} />
          </Suspense>
        </section>
      </div>
    </>
  );
}

async function Results({ query }: { query: URLSearchParams }) {
  let page: JobPage | null = null;
  let error: string | null = null;
  try {
    page = await searchJobs(query);
  } catch (caught) {
    error =
      caught instanceof ApiError && caught.status === 422
        ? "Some filters are not valid. Adjust them and try again."
        : "Jobs could not be loaded right now.";
  }
  const now = new Date();
  const filtered = hasFilters(query);
  // Signed-in visitors see how many of each job's listed skills their
  // profile shows (read-only; the order of results is unchanged).
  const fits: FitCounts =
    page && page.items.length && (await sessionToken())
      ? await me.fitCounts(page.items.map((j) => j.id)).catch(() => ({}) as FitCounts)
      : {};
  return (
    <>
      {error ? <ErrorState message={error} /> : null}
      {page && page.items.length === 0 ? (
        <EmptyState title={filtered ? "No jobs match these filters" : "No jobs listed yet"}>
          <p>
            {filtered
              ? "Try removing a filter or searching for a broader term."
              : "SCREED only shows listings from approved sources, and none are live yet. Check back soon."}
          </p>
          {filtered ? <Link href="/jobs">Clear all filters</Link> : null}
        </EmptyState>
      ) : null}
      {page && page.items.length > 0 ? (
        <>
          <p className="muted small" aria-live="polite">
            Showing {page.items.length} job{page.items.length === 1 ? "" : "s"}
            {query.has("cursor") ? " (later page)" : ""}.
          </p>
          <ul className="list-plain job-list">
            {page.items.map((job) => (
              <li key={job.id}>
                <JobCard job={job} now={now}>
                  <FitLine counts={fits[job.id]} />
                </JobCard>
              </li>
            ))}
          </ul>
          <Pagination
            isFirst={!query.has("cursor")}
            firstHref={pageHref("/jobs", query, null)}
            nextHref={page.next_cursor ? pageHref("/jobs", query, page.next_cursor) : null}
          />
        </>
      ) : null}
      {page && filtered && Object.keys(savedSearchQuery(query)).length > 0 ? (
        <div className="panel">
          <h3>Get told about new jobs like these</h3>
          <SaveSearchButton
            query={savedSearchQuery(query)}
            suggestedName={query.get("q") || "My search"}
          />
        </div>
      ) : null}
    </>
  );
}
