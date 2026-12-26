import Link from "next/link";

import { Pagination } from "@/components/Pagination";
import { PutAsideList } from "@/components/PutAsideList";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, type RawParams } from "@/lib/search";

export const metadata = { title: "Hidden jobs" };

export default async function HiddenPage({ searchParams }: { searchParams: Promise<RawParams> }) {
  await requireLinkedAccount("/hidden");
  const raw = await searchParams;
  const query = new URLSearchParams({ limit: "50" });
  if (typeof raw.cursor === "string" && raw.cursor.length <= 500) query.set("cursor", raw.cursor);
  const page = await me.hidden(query);
  return (
    <>
      <PageHead
        title="Hidden jobs"
        lede="Jobs you removed from your lists in the last 3 days. After that a job is cleared from this page and does not come back."
      />
      {/* Stays mounted when the list empties, so its last message can be read. */}
      <PutAsideList
        kind="hidden"
        items={page.items.map((item) => ({ ...item, at: item.hidden_at }))}
        total={page.total}
      />
      {page.items.length === 0 ? (
        <EmptyState title={page.total ? "Nothing more on this page" : "No hidden jobs"}>
          <p>
            Press the X on any job to hide it from your lists. You can bring it back here for 3
            days.
          </p>
          <Link className="button" href={page.total ? "/hidden" : "/jobs"}>
            {page.total ? "See your hidden jobs" : "Find jobs"}
          </Link>
        </EmptyState>
      ) : (
        <Pagination
          isFirst={!query.has("cursor")}
          firstHref="/hidden"
          nextHref={
            page.next_cursor ? pageHref("/hidden", new URLSearchParams(), page.next_cursor) : null
          }
        />
      )}
    </>
  );
}
