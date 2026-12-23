import Link from "next/link";

import { ApplicationPipeline } from "@/components/ApplicationPipeline";
import { Funnel } from "@/components/Funnel";
import { EmptyState } from "@/components/States";
import { DateLeaf, PageHead, Panel } from "@/components/ui";
import type { ApplicationOut } from "@/lib/api/types";
import { STATUSES, statusLabel } from "@/lib/applications";
import { me } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import type { RawParams } from "@/lib/search";

export const metadata = { title: "Applications" };

const DATE = /^\d{4}-\d{2}-\d{2}$/;

function text(raw: RawParams, key: string, max = 100): string {
  const value = raw[key];
  return typeof value === "string" ? value.trim().slice(0, max) : "";
}

function FollowUps({ title, items }: { title: string; items: ApplicationOut[] }) {
  if (!items.length) return null;
  return (
    <Panel title={title} id={title.toLowerCase().replace(/\W+/g, "-")}>
      <ul className="rows small">
        {items.map((a) => (
          <li key={a.id}>
            <Link className="item__title" href={`/applications/${a.id}`}>
              {a.company_name}
            </Link>
            <div className="muted">
              {a.job_title}, {formatDateTime(a.next_follow_up_at)}
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export default async function ApplicationsPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/applications");
  const raw = await searchParams;
  const view = text(raw, "view") === "list" ? "list" : "board";
  const query = new URLSearchParams({ limit: "200" });
  const filters = {
    q: text(raw, "q"),
    status: text(raw, "status"),
    location: text(raw, "location"),
    source: text(raw, "source"),
    applied_from: text(raw, "applied_from"),
    applied_to: text(raw, "applied_to"),
    sort: text(raw, "sort"),
  };
  if (filters.q) query.set("q", filters.q);
  if ((STATUSES as readonly string[]).includes(filters.status)) query.set("status", filters.status);
  if (filters.location) query.set("location", filters.location);
  if (filters.source) query.set("source", filters.source);
  if (DATE.test(filters.applied_from)) query.set("applied_from", filters.applied_from);
  if (DATE.test(filters.applied_to)) query.set("applied_to", filters.applied_to);
  if (["updated", "applied", "company", "follow_up"].includes(filters.sort))
    query.set("sort", filters.sort);
  const [page, overview] = await Promise.all([me.applications(query), me.applicationOverview()]);
  const filtered = [...query.keys()].some((k) => k !== "limit" && k !== "sort");
  const moreFilters = ["location", "source", "applied_from", "applied_to"].some((k) =>
    query.has(k),
  );
  const attention =
    overview.upcoming_interviews.length +
      overview.overdue_follow_ups.length +
      overview.follow_ups_due_soon.length >
    0;
  const viewHref = (v: string) => {
    const next = new URLSearchParams(query);
    next.delete("limit");
    next.set("view", v);
    return `/applications?${next.toString()}`;
  };
  return (
    <>
      <PageHead
        title="Applications"
        lede="Every application, its stage and what is due."
        actions={
          <Link className="button" href="/applications/new">
            Add application
          </Link>
        }
      />
      {overview.total === 0 ? (
        <EmptyState title="Track your first application">
          <p>
            Keep every application in one place: status, contacts, interviews and follow-ups. Open a
            job and choose <strong>Track application</strong>, convert a saved job, or add an
            application you made elsewhere.
          </p>
          <p className="small">
            Saving a job never marks it as applied. Reminders for follow-ups and interviews go to
            your linked Telegram account.
          </p>
          <span className="row">
            <Link className="button" href="/applications/new">
              Add an application
            </Link>
            <Link className="button button--secondary" href="/saved">
              Your saved jobs
            </Link>
          </span>
        </EmptyState>
      ) : (
        <div className="stack">
          <Funnel byStatus={overview.by_status} label="Pipeline summary" />
          {attention ? (
            <div className="grid-2">
              {overview.upcoming_interviews.length ? (
                <Panel title="Upcoming interviews" id="upcoming-title">
                  <ul className="rows">
                    {overview.upcoming_interviews.map((i) => (
                      <li key={i.id} className="with-when">
                        <DateLeaf iso={i.scheduled_at} />
                        <div className="small">
                          <Link className="item__title" href={`/applications/${i.application_id}`}>
                            {i.company_name}
                          </Link>
                          <p className="muted">
                            {i.job_title}, {formatDateTime(i.scheduled_at)}
                          </p>
                        </div>
                      </li>
                    ))}
                  </ul>
                </Panel>
              ) : null}
              <FollowUps title="Overdue follow-ups" items={overview.overdue_follow_ups} />
              <FollowUps title="Follow-ups this week" items={overview.follow_ups_due_soon} />
            </div>
          ) : null}

          <form className="stack stack--tight" role="search" aria-label="Filter applications">
            <input type="hidden" name="view" value={view} />
            <div className="toolbar">
              <div className="field">
                <label htmlFor="app-q">Company or title</label>
                <input id="app-q" name="q" type="search" defaultValue={filters.q} maxLength={100} />
              </div>
              <div className="field">
                <label htmlFor="app-status">Status</label>
                <select id="app-status" name="status" defaultValue={query.get("status") ?? ""}>
                  <option value="">All</option>
                  {STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {statusLabel(s)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="app-sort">Sort</label>
                <select id="app-sort" name="sort" defaultValue={query.get("sort") ?? "updated"}>
                  <option value="updated">Recently updated</option>
                  <option value="applied">Application date</option>
                  <option value="company">Company</option>
                  <option value="follow_up">Next follow-up</option>
                </select>
              </div>
              <div className="row">
                <button className="button button--secondary" type="submit">
                  Apply filters
                </button>
                {filtered ? <Link href={`/applications?view=${view}`}>Clear</Link> : null}
              </div>
            </div>
            <details open={moreFilters}>
              <summary>More filters</summary>
              <div className="toolbar">
                <div className="field">
                  <label htmlFor="app-location">Location</label>
                  <input
                    id="app-location"
                    name="location"
                    defaultValue={filters.location}
                    maxLength={100}
                  />
                </div>
                <div className="field">
                  <label htmlFor="app-source">Source</label>
                  <input
                    id="app-source"
                    name="source"
                    defaultValue={filters.source}
                    maxLength={100}
                  />
                </div>
                <div className="field">
                  <label htmlFor="app-from">Applied from</label>
                  <input
                    id="app-from"
                    name="applied_from"
                    type="date"
                    defaultValue={query.get("applied_from") ?? ""}
                  />
                </div>
                <div className="field">
                  <label htmlFor="app-to">Applied to</label>
                  <input
                    id="app-to"
                    name="applied_to"
                    type="date"
                    defaultValue={query.get("applied_to") ?? ""}
                  />
                </div>
              </div>
            </details>
          </form>

          <div className="row row--between">
            <p className="muted small" role="status">
              {page.total} shown
            </p>
            <nav aria-label="View" className="segmented">
              <Link href={viewHref("board")} aria-current={view === "board" ? "page" : undefined}>
                Board
              </Link>
              <Link href={viewHref("list")} aria-current={view === "list" ? "page" : undefined}>
                List
              </Link>
            </nav>
          </div>
          {page.items.length === 0 ? (
            <p className="notice">No applications match these filters.</p>
          ) : (
            <ApplicationPipeline items={page.items} view={view} now={new Date().toISOString()} />
          )}
        </div>
      )}
    </>
  );
}
