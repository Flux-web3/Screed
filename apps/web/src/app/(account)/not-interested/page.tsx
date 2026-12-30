import Link from "next/link";

import { Pagination } from "@/components/Pagination";
import { PutAsideList } from "@/components/PutAsideList";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, type RawParams } from "@/lib/search";

export const metadata = { title: "Not interested" };

export default async function NotInterestedPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/not-interested", searchParams);
  const raw = await searchParams;
  const query = new URLSearchParams({ limit: "50" });
  if (typeof raw.cursor === "string" && raw.cursor.length <= 500) query.set("cursor", raw.cursor);
  const page = await me.notInterested(query);
  return (
    <>
      <PageHead
        title="Not interested"
        lede="Jobs SCREED no longer recommends: not on Home, not among new finds, and without alerts. They stay in your search and matches with this label and the same score."
      />
      {/* Stays mounted when the list empties, so its last message can be read. */}
      <PutAsideList
        kind="not_interested"
        items={page.items.map((item) => ({ ...item, at: item.not_interested_at }))}
        total={page.total}
      />
      {page.items.length === 0 ? (
        <EmptyState
          title={page.total ? "Nothing more on this page" : "No jobs marked “Not interested”"}
        >
          <p>
            Press “Not interested” on any job SCREED should not recommend to you. To remove a job
            from your lists, hide it instead.
          </p>
          <Link className="button" href={page.total ? "/not-interested" : "/jobs"}>
            {page.total ? "See the first page" : "Find jobs"}
          </Link>
        </EmptyState>
      ) : (
        <Pagination
          isFirst={!query.has("cursor")}
          firstHref="/not-interested"
          nextHref={
            page.next_cursor
              ? pageHref("/not-interested", new URLSearchParams(), page.next_cursor)
              : null
          }
        />
      )}
    </>
  );
}
