import Link from "next/link";

import { Pagination } from "@/components/Pagination";
import { PostedWithin } from "@/components/PostedWithin";
import { SavedJobsList } from "@/components/SavedJobsList";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, postedWithin, type RawParams } from "@/lib/search";

export const metadata = { title: "Saved jobs" };

export default async function SavedPage({ searchParams }: { searchParams: Promise<RawParams> }) {
  await requireLinkedAccount("/saved", searchParams);
  const raw = await searchParams;
  const query = new URLSearchParams({ limit: "100" });
  if (typeof raw.cursor === "string" && raw.cursor.length <= 500) query.set("cursor", raw.cursor);
  const within = postedWithin(raw);
  if (within) query.set("posted_within_days", String(within));
  const posted = raw.sort === "posted";
  if (posted) query.set("sort", "posted");
  const words = typeof raw.q === "string" ? raw.q.trim().slice(0, 100) : "";
  if (words) query.set("q", words);
  const offered = raw.offered === "true" || raw.offered === "false" ? raw.offered : "";
  if (offered) query.set("offered", offered);
  const narrowed = Boolean(within || words || offered);
  const page = await me.saved(query);
  const applications = await me
    .applicationsForJobs(page.items.map((item) => item.job.id))
    .catch(() => []);
  return (
    <>
      <PageHead
        title="Saved jobs"
        lede="Jobs you kept. Mark one as applied to move it into your pipeline."
      />
      {page.items.length || narrowed ? (
        <form
          method="get"
          action="/saved"
          className="toolbar-line"
          aria-label="Filter and sort saved jobs"
        >
          <div className="field field--inline">
            <label htmlFor="saved-filter">Filter</label>
            <input
              id="saved-filter"
              name="q"
              type="search"
              maxLength={100}
              defaultValue={words}
              placeholder="Title, company, skill"
            />
          </div>
          <div className="field field--inline">
            <label htmlFor="saved-status">Status</label>
            <select id="saved-status" name="offered" defaultValue={offered}>
              <option value="">All</option>
              <option value="true">Open</option>
              <option value="false">Closed or no longer active</option>
            </select>
          </div>
          <PostedWithin
            className="field field--inline"
            chosen={within ? String(within) : null}
            all="Any date"
          />
          <div className="field field--inline">
            <label htmlFor="sort">Sort by</label>
            <select id="sort" name="sort" defaultValue={posted ? "posted" : ""}>
              <option value="">Saved last</option>
              <option value="posted">Date posted, newest first</option>
            </select>
          </div>
          <button className="button button--secondary button--small" type="submit">
            Show
          </button>
        </form>
      ) : null}
      {page.items.length === 0 && narrowed ? (
        <EmptyState title="No saved jobs match these filters">
          <Link className="button button--secondary" href="/saved">
            See all saved jobs
          </Link>
        </EmptyState>
      ) : page.items.length === 0 ? (
        <EmptyState title="No saved jobs yet">
          <p>
            Save jobs from search or your recommendations to keep them here. Closed jobs stay in
            your history.
          </p>
          <Link className="button" href="/jobs">
            Find jobs
          </Link>
        </EmptyState>
      ) : (
        <>
          <SavedJobsList
            items={page.items}
            now={new Date().toISOString()}
            applications={Object.fromEntries(applications.map((a) => [a.job_id, a]))}
          />
          <Pagination
            isFirst={!query.has("cursor")}
            firstHref={pageHref("/saved", query, null)}
            nextHref={page.next_cursor ? pageHref("/saved", query, page.next_cursor) : null}
          />
        </>
      )}
    </>
  );
}
