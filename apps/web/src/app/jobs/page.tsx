import type { Metadata } from "next";
import Link from "next/link";

import { JobCard } from "@/components/JobCard";
import { Pagination } from "@/components/Pagination";
import { SaveSearchButton } from "@/components/SaveSearchButton";
import { SearchFilters } from "@/components/SearchFilters";
import { EmptyState, ErrorState } from "@/components/States";
import { searchJobs } from "@/lib/api/server";
import { ApiError } from "@/lib/api/errors";
import type { JobPage } from "@/lib/api/types";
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

export default async function JobsPage({ searchParams }: Props) {
  const query = jobQuery(await searchParams);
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
  return (
    <>
      <h1>Find jobs</h1>
      <div className="layout-sidebar">
        <aside aria-label="Filters" className="card">
          <SearchFilters query={query} />
        </aside>
        <section aria-labelledby="results-title">
          <h2 id="results-title" className="visually-hidden">
            Results
          </h2>
          {filtered && Object.keys(savedSearchQuery(query)).length > 0 ? (
            <SaveSearchButton
              query={savedSearchQuery(query)}
              suggestedName={query.get("q") || "My search"}
            />
          ) : null}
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
              <p className="muted" aria-live="polite">
                Showing {page.items.length} job{page.items.length === 1 ? "" : "s"}
                {query.has("cursor") ? " (later page)" : ""}.
              </p>
              <ul className="list-plain job-list">
                {page.items.map((job) => (
                  <li key={job.id}>
                    <JobCard job={job} now={now} />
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
        </section>
      </div>
    </>
  );
}
