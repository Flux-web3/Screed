import Link from "next/link";

import { Agenda } from "@/components/Agenda";
import { ApplicationPipeline } from "@/components/ApplicationPipeline";
import { RecordReview } from "@/components/RecordReview";
import { Pop } from "@/components/Pop";
import { StageStrip } from "@/components/StageStrip";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { STATUSES, statusLabel } from "@/lib/applications";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import type { RawParams } from "@/lib/search";

export const metadata = { title: "Applications" };

const DATE = /^\d{4}-\d{2}-\d{2}$/;

function text(raw: RawParams, key: string, max = 100): string {
  const value = raw[key];
  return typeof value === "string" ? value.trim().slice(0, max) : "";
}

export default async function ApplicationsPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/applications", searchParams);
  const raw = await searchParams;
  const view = text(raw, "view") === "list" ? "list" : "board";
  const archive = text(raw, "archived") === "true";
  const query = new URLSearchParams({ limit: "200" });
  if (archive) query.set("archived", "true");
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
  const filtered = [...query.keys()].some((k) => !["limit", "sort", "archived"].includes(k));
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
  // The same search in the archive, or back on the board.
  const elsewhere = new URLSearchParams(query);
  elsewhere.delete("limit");
  elsewhere.set("view", view);
  if (archive) elsewhere.delete("archived");
  else elsewhere.set("archived", "true");
  const board = `/applications?view=${view}`;
  const active = ["status", "location", "source", "applied_from", "applied_to"].filter((k) =>
    query.has(k),
  ).length;
  const now = new Date();
  return (
    <>
      <RecordReview />
      <PageHead
        title={archive ? "Archived applications" : "Applications"}
        lede={
          archive
            ? "Out of the way, with their stage and history. Nothing here reminds you. Give one a new stage, or open it, to take it back out."
            : undefined
        }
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
            job and press <strong>Apply</strong>: it is tracked from then on. You can also convert a
            saved job, or add an application you made elsewhere.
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
          {/* On a wide board the columns already say this. */}
          {archive ? null : (
            <div className={view === "board" ? "narrow-only" : undefined}>
              <StageStrip
                byStatus={overview.by_status}
                current={query.get("status") ?? ""}
                label="Pipeline summary"
              />
            </div>
          )}
          {attention && !archive ? (
            <section className="due-strip" aria-labelledby="due-title">
              <h2 id="due-title">Coming up</h2>
              <Agenda overview={overview} now={now} limit={6} />
            </section>
          ) : null}

          <form className="toolbar-line" role="search" aria-label="Filter applications">
            <input type="hidden" name="view" value={view} />
            {archive ? <input type="hidden" name="archived" value="true" /> : null}
            <div className="field toolbar-line__search">
              <label htmlFor="app-q" className="visually-hidden">
                Company or title
              </label>
              <input
                id="app-q"
                name="q"
                type="search"
                defaultValue={filters.q}
                maxLength={100}
                placeholder="Company or title"
              />
            </div>
            <Pop label={active ? `Filters (${active})` : "Filters"} active={active > 0}>
              <div className="grid-2 grid-2--even">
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
              <button className="button button--small" type="submit">
                Apply filters
              </button>
            </Pop>
            {filtered ? (
              <Link className="small" href={archive ? `${board}&archived=true` : board}>
                Clear
              </Link>
            ) : null}
            <div className="toolbar-line__end row">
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
          </form>
          {page.items.length === 0 ? (
            <p className="notice">
              {filtered
                ? "No applications match these filters."
                : archive
                  ? "Nothing is archived."
                  : "Everything you track is archived."}
            </p>
          ) : (
            <ApplicationPipeline items={page.items} view={view} now={now.toISOString()} />
          )}
          {archive || page.elsewhere ? (
            <p className="small">
              <Link href={`/applications?${elsewhere.toString()}`}>
                {archive ? "Back to your applications" : `${page.elsewhere} more in the archive`}
              </Link>
            </p>
          ) : null}
        </div>
      )}
    </>
  );
}
