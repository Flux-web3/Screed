import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { HideableJob, HideJobButton, HideJobs } from "@/components/HideJobs";
import { JobCard } from "@/components/JobCard";
import { Pagination } from "@/components/Pagination";
import { SaveJobButton } from "@/components/SaveJobButton";
import { SaveSearchButton } from "@/components/SaveSearchButton";
import { ActiveFilters, SearchFilters } from "@/components/SearchFilters";
import { EmptyState, ErrorState, LoadingList } from "@/components/States";
import { Meter, PageHead } from "@/components/ui";
import { me, searchJobs, sessionToken } from "@/lib/api/server";
import { ApiError } from "@/lib/api/errors";
import type { JobPage } from "@/lib/api/types";
import type { FitCounts } from "@/lib/profile";
import {
  fitQuery,
  hasFilters,
  jobQuery,
  pageHref,
  savedSearchQuery,
  type RawParams,
} from "@/lib/search";

type Props = { searchParams: Promise<RawParams> };

export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const { query } = fitQuery(jobQuery(await searchParams));
  const q = query
    .getAll("q")
    .map((role) => `“${role}”`)
    .join(" or ");
  return {
    title: q ? `Jobs matching ${q}` : "Find jobs",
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
        half={counts.unconfirmed}
        text={text}
        hideLabel
      />
      <p className="small muted">{text}</p>
    </div>
  );
}

export default async function JobsPage({ searchParams }: Props) {
  // More roles or places than one search takes wait in their box, and the page says so.
  const asked = jobQuery(await searchParams);
  const { query } = fitQuery(asked);
  const countries = query.getAll("country");
  return (
    <>
      <PageHead title="Find jobs" />
      <div className="stack">
        <SearchFilters key={`filters-${asked}`} query={asked} />
        <ActiveFilters query={asked} />
        <section aria-labelledby="results-title" className="stack">
          <h2 id="results-title" className="visually-hidden">
            Results
          </h2>
          <Suspense key={query.toString()} fallback={<LoadingList label="Loading jobs" />}>
            <Results query={query} />
          </Suspense>
        </section>
        {countries.length > 0 ? (
          <p className="small muted">
            Remote jobs that don&apos;t say where they hire are left out while a country is chosen.
          </p>
        ) : null}
        <p className="small muted">Every job links to the original posting, where you apply.</p>
        {countries.length === 0 || countries.includes("NG") ? (
          <p className="small muted">
            Looking in Nigeria? You can also search these boards directly:{" "}
            {nigerianBoards(query.get("q")).map(({ name, href }, index) => (
              <span key={name}>
                {index > 0 ? " · " : null}
                <a href={href} target="_blank" rel="noopener noreferrer nofollow">
                  {name}
                </a>
              </span>
            ))}
          </p>
        ) : null}
      </div>
    </>
  );
}

/** Links to these boards' own search, with the visitor's keywords. */
function nigerianBoards(keywords: string | null): { name: string; href: string }[] {
  const words = keywords?.trim();
  const search = words ? encodeURIComponent(words) : null;
  return [
    {
      name: "Jobberman",
      href: `https://www.jobberman.com/jobs${search ? `?q=${search}` : ""}`,
    },
    {
      name: "MyJobNigeria",
      href: `https://www.myjobnigeria.com/${search ? `?s=${search}` : ""}`,
    },
  ];
}

/** The way to the wider search, for someone who looked through the jobs with that title. */
function WholeAdverts({ query }: { query: URLSearchParams }) {
  if (!query.has("q") || query.has("search_in")) return null;
  const wider = new URLSearchParams(query);
  wider.set("search_in", "advert");
  return (
    <p className="small">
      <Link href={pageHref("/jobs", wider, null)}>
        Also show jobs that only mention these words
      </Link>
    </p>
  );
}

async function Results({ query }: { query: URLSearchParams }) {
  let page: JobPage | null = null;
  let error: string | null = null;
  const token = await sessionToken();
  try {
    page = await searchJobs(query, token);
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
  const [fits, saved]: [FitCounts, Set<string>] =
    page && page.items.length && token
      ? await Promise.all([
          me.fitCounts(page.items.map((j) => j.id)).catch(() => ({}) as FitCounts),
          me.savedIds(),
        ])
      : [{}, new Set()];
  return (
    <HideJobs>
      {error ? <ErrorState message={error} /> : null}
      {page && page.items.length === 0 ? (
        <EmptyState title={filtered ? "No jobs match these filters" : "No jobs listed yet"}>
          <p>
            {filtered
              ? query.has("q")
                ? "A search finds the jobs that are this role or close to it. Try fewer words, or remove a filter."
                : "Try removing a filter."
              : "No job source is live yet. Check back soon."}
          </p>
          <WholeAdverts query={query} />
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
              <HideableJob key={job.id} job={job}>
                <JobCard
                  job={job}
                  now={now}
                  actions={
                    token ? (
                      <>
                        <SaveJobButton jobId={job.id} initiallySaved={saved.has(job.id)} />
                        <HideJobButton jobId={job.id} title={job.title} />
                      </>
                    ) : null
                  }
                >
                  <FitLine counts={fits[job.id]} />
                </JobCard>
              </HideableJob>
            ))}
          </ul>
          <Pagination
            isFirst={!query.has("cursor")}
            firstHref={pageHref("/jobs", query, null)}
            nextHref={page.next_cursor ? pageHref("/jobs", query, page.next_cursor) : null}
          />
          {page.next_cursor ? null : <WholeAdverts query={query} />}
        </>
      ) : null}
      {page && filtered && Object.keys(savedSearchQuery(query)).length > 0 ? (
        <div className="panel panel--box">
          <h3>Get told when more jobs like these are found</h3>
          <SaveSearchButton
            query={savedSearchQuery(query)}
            suggestedName={query.getAll("q").join(", ") || "My search"}
          />
        </div>
      ) : null}
    </HideJobs>
  );
}
