import Link from "next/link";

import { Pagination } from "@/components/Pagination";
import { SavedJobsList } from "@/components/SavedJobsList";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, type RawParams } from "@/lib/search";

export const metadata = { title: "Saved jobs" };

export default async function SavedPage({ searchParams }: { searchParams: Promise<RawParams> }) {
  await requireLinkedAccount("/saved");
  const raw = await searchParams;
  const query = new URLSearchParams({ limit: "100" });
  if (typeof raw.cursor === "string" && raw.cursor.length <= 500) query.set("cursor", raw.cursor);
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
      {page.items.length === 0 ? (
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
            firstHref="/saved"
            nextHref={
              page.next_cursor ? pageHref("/saved", new URLSearchParams(), page.next_cursor) : null
            }
          />
        </>
      )}
    </>
  );
}
