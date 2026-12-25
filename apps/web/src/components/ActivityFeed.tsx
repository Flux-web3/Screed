import Link from "next/link";

import type { ActivityPage } from "@/lib/api/types";
import { EVENT_GROUPS } from "@/lib/applications";

import { EventText } from "./ApplicationHistory";

/** The histories of all applications as one, latest first. */
export function ActivityFeed({
  page,
  from,
  size,
  what,
  href,
}: {
  page: ActivityPage;
  from: number;
  size: number;
  what: string;
  href: (next: { what?: string; from?: number }) => string;
}) {
  return (
    <section className="panel" aria-labelledby="feed-title">
      <h2 id="feed-title">Timeline</h2>
      <nav aria-label="Kind of entry" className="kinds">
        <Link href={href({})} aria-current={what ? undefined : "page"}>
          Everything
        </Link>
        {Object.entries(EVENT_GROUPS).map(([key, group]) => (
          <Link
            key={key}

            href={href({ what: key })}
            aria-current={what === key ? "page" : undefined}
          >
            {group.label}
          </Link>
        ))}
      </nav>
      {page.items.length ? (
        <ol className="timeline" aria-label="Timeline of all applications" start={from + 1}>
          {page.items.map((item) => (
            <li key={item.id}>
              <Link href={`/applications/${item.application_id}`}>
                {item.job_title}, {item.company_name}
              </Link>
              <EventText event={item} />
            </li>
          ))}
        </ol>
      ) : (
        <p className="small muted">Nothing recorded here.</p>
      )}
      <nav className="row" aria-label="Pages of the timeline">
        {from > 0 ? (
          <Link rel="prev" href={href({ what, from: Math.max(0, from - size) })}>
            Newer
          </Link>
        ) : null}
        {from + size < page.total ? (
          <Link rel="next" href={href({ what, from: from + size })}>
            Older
          </Link>
        ) : null}
      </nav>
    </section>
  );
}
