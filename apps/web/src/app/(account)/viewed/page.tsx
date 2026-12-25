import Link from "next/link";

import { Pagination } from "@/components/Pagination";
import { PutAsideList } from "@/components/PutAsideList";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, type RawParams } from "@/lib/search";

export const metadata = { title: "Viewed jobs" };

export default async function ViewedPage({ searchParams }: { searchParams: Promise<RawParams> }) {
  await requireLinkedAccount("/viewed");
  const raw = await searchParams;
  const query = new URLSearchParams({ limit: "50" });
  if (typeof raw.cursor === "string" && raw.cursor.length <= 500) query.set("cursor", raw.cursor);
  const page = await me.viewed(query);
  return (
    <>
      <PageHead
        title="Viewed jobs"
        lede="Jobs you have opened, the latest first. They no longer appear in your search and matches."
      />
      {/* Stays mounted when the list empties, so its last message can be read. */}
      <PutAsideList
        kind="viewed"
        items={page.items.map((item) => ({ ...item, at: item.viewed_at }))}
        total={page.total}
      />
      {page.items.length === 0 ? (
        <EmptyState title={page.total ? "Nothing more on this page" : "No viewed jobs"}>
          <p>A job you open moves here, so your lists only show what you have not looked at yet.</p>
          <Link className="button" href={page.total ? "/viewed" : "/jobs"}>
            {page.total ? "See your viewed jobs" : "Find jobs"}
          </Link>
        </EmptyState>
      ) : (
        <Pagination
          isFirst={!query.has("cursor")}
          firstHref="/viewed"
          nextHref={
            page.next_cursor ? pageHref("/viewed", new URLSearchParams(), page.next_cursor) : null
          }
        />
      )}
    </>
  );
}
