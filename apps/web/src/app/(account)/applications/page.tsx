import Link from "next/link";

import { ApplicationPipeline } from "@/components/ApplicationPipeline";
import { EmptyState } from "@/components/States";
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

function ShortList({
  title,
  items,
  empty,
}: {
  title: string;
  items: ApplicationOut[];
  empty: string;
}) {
  return (
    <section className="card" aria-label={title}>
      <h2 style={{ fontSize: "1rem", marginTop: 0 }}>{title}</h2>
      {items.length === 0 ? (
        <p className="small muted">{empty}</p>
      ) : (
        <ul className="list-plain stack" style={{ gap: 4 }}>
          {items.map((a) => (
            <li key={a.id} className="small">
              <Link href={`/applications/${a.id}`}>{a.job_title}</Link> · {a.company_name}
              {a.next_follow_up_at ? ` — ${formatDateTime(a.next_follow_up_at)}` : ""}
            </li>
          ))}
        </ul>
      )}
    </section>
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
  const viewHref = (v: string) => {
    const next = new URLSearchParams(query);
    next.delete("limit");
    next.set("view", v);
    return `/applications?${next.toString()}`;
  };
  return (
    <>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1 style={{ marginBottom: 0 }}>Applications</h1>
        <span className="row">
          <Link className="button button--secondary button--small" href="/applications/analytics">
            Analytics
          </Link>
          <Link className="button button--small" href="/applications/new">
            Add application
          </Link>
        </span>
      </div>

      {overview.total === 0 ? (
        <EmptyState title="Track your first application">
          <p>
            Keep every application in one place: status, contacts, interviews and follow-ups. Open a
            job and choose <strong>Track application</strong>, convert a saved job, or add an
            application you made elsewhere.
          </p>
          <p className="small muted">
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
        <>
          <p className="muted" aria-label="Pipeline summary">
            {overview.total} application{overview.total === 1 ? "" : "s"}
            {STATUSES.filter((s) => overview.by_status[s]).map(
              (s) => ` · ${statusLabel(s)} ${overview.by_status[s]}`,
            )}
          </p>
          <div className="grid-2" style={{ gap: 12 }}>
            <section className="card" aria-label="Upcoming interviews">
              <h2 style={{ fontSize: "1rem", marginTop: 0 }}>Upcoming interviews</h2>
              {overview.upcoming_interviews.length === 0 ? (
                <p className="small muted">No interviews in the next 30 days.</p>
              ) : (
                <ul className="list-plain stack" style={{ gap: 4 }}>
                  {overview.upcoming_interviews.map((i) => (
                    <li key={i.id} className="small">
                      {formatDateTime(i.scheduled_at)} —{" "}
                      <Link href={`/applications/${i.application_id}`}>{i.job_title}</Link> ·{" "}
                      {i.company_name}
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <ShortList
              title="Overdue follow-ups"
              items={overview.overdue_follow_ups}
              empty="Nothing overdue."
            />
            <ShortList
              title="Follow-ups this week"
              items={overview.follow_ups_due_soon}
              empty="No follow-ups due in the next 7 days."
            />
            <ShortList
              title="Recently updated"
              items={overview.recently_updated}
              empty="No recent changes."
            />
          </div>

          <form
            className="card row"
            role="search"
            aria-label="Filter applications"
            style={{ marginTop: 16 }}
          >
            <input type="hidden" name="view" value={view} />
            <div className="field" style={{ flex: 2, marginBottom: 0 }}>
              <label htmlFor="app-q">Company or title</label>
              <input id="app-q" name="q" type="search" defaultValue={filters.q} maxLength={100} />
            </div>
            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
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
            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
              <label htmlFor="app-location">Location</label>
              <input
                id="app-location"
                name="location"
                defaultValue={filters.location}
                maxLength={100}
              />
            </div>
            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
              <label htmlFor="app-source">Source</label>
              <input id="app-source" name="source" defaultValue={filters.source} maxLength={100} />
            </div>
            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
              <label htmlFor="app-from">Applied from</label>
              <input
                id="app-from"
                name="applied_from"
                type="date"
                defaultValue={query.get("applied_from") ?? ""}
              />
            </div>
            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
              <label htmlFor="app-to">Applied to</label>
              <input
                id="app-to"
                name="applied_to"
                type="date"
                defaultValue={query.get("applied_to") ?? ""}
              />
            </div>
            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
              <label htmlFor="app-sort">Sort</label>
              <select id="app-sort" name="sort" defaultValue={query.get("sort") ?? "updated"}>
                <option value="updated">Recently updated</option>
                <option value="applied">Application date</option>
                <option value="company">Company</option>
                <option value="follow_up">Next follow-up</option>
              </select>
            </div>
            <button className="button button--small" type="submit">
              Apply filters
            </button>
            {filtered ? (
              <Link className="small" href={`/applications?view=${view}`}>
                Clear
              </Link>
            ) : null}
          </form>

          <div className="row" style={{ justifyContent: "space-between", margin: "16px 0 8px" }}>
            <p className="muted" role="status" style={{ margin: 0 }}>
              {page.total} shown
            </p>
            <nav aria-label="View" className="row">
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
        </>
      )}
    </>
  );
}
