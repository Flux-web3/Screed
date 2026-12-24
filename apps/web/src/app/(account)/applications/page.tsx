import Link from "next/link";

import { ActivityFeed } from "@/components/ActivityFeed";
import { Agenda } from "@/components/Agenda";
import { ApplicationPipeline } from "@/components/ApplicationPipeline";
import { Pop } from "@/components/Pop";
import { StageStrip } from "@/components/StageStrip";
import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { EVENT_GROUPS, STATUSES, statusLabel } from "@/lib/applications";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import type { RawParams } from "@/lib/search";

export const metadata = { title: "Applications" };

/** Entries of the timeline on one page. */
const FEED = 50;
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
  await requireLinkedAccount("/applications");
  const raw = await searchParams;
  const wanted = text(raw, "view");
  const view = ["list", "timeline", "archived"].includes(wanted) ? wanted : "board";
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
  const request = new URLSearchParams(query);
  if (view === "archived") request.set("archived", "true");
  const what = EVENT_GROUPS[text(raw, "what")] ? text(raw, "what") : "";
  const from = Math.max(0, Math.min(9950, Math.trunc(Number(text(raw, "from"))) || 0));
  const history = new URLSearchParams(query);
  history.set("limit", String(FEED));
  history.set("offset", String(from));
  history.delete("sort");
  for (const kind of EVENT_GROUPS[what]?.kinds ?? []) history.append("kind", kind);
  const [page, overview, feed] = await Promise.all([
    me.applications(request),
    me.applicationOverview(),
    view === "timeline" ? me.applicationActivity(history) : null,
  ]);
  const filtered = [...query.keys()].some((k) => k !== "limit" && k !== "sort");
  const attention =
    overview.upcoming_interviews.length +
      overview.overdue_follow_ups.length +
      overview.follow_ups_due_soon.length +
      overview.suggested_follow_ups.length +
      overview.offers_to_answer.length +
      overview.deadlines.length >
    0;
  const viewHref = (v: string) => {
    const next = new URLSearchParams(query);
    next.delete("limit");
    next.set("view", v);
    return `/applications?${next.toString()}`;
  };
  const active = ["status", "location", "source", "applied_from", "applied_to"].filter((k) =>
    query.has(k),
  ).length;
  const now = new Date();
  return (
    <>
      <PageHead
        title="Applications"
        actions={
          <Link className="button" href="/applications/new">
            Add a job
          </Link>
        }
      />
      {overview.total + overview.archived === 0 ? (
        <EmptyState title="Track your first application">
          <p>
            Keep every application in one place: status, contacts, interviews and follow-ups. Open a
            job and choose <strong>Track application</strong>, convert a saved job, or add one from
            elsewhere with its link, its text, a file or a screenshot.
          </p>
          <p className="small">
            Saving or tracking a job never marks it as applied: you say when you applied. If you
            turn reminders on in your alert settings, those for follow-ups and interviews go to your
            linked Telegram account.
          </p>
          <span className="row">
            <Link className="button" href="/applications/new">
              Add a job from elsewhere
            </Link>
            <Link className="button button--secondary" href="/saved">
              Your saved jobs
            </Link>
          </span>
        </EmptyState>
      ) : (
        <div className="stack">
          {/* On a wide board the columns already say this. */}
          {view !== "archived" ? (
            <div className={view === "board" ? "narrow-only" : undefined}>
              <StageStrip
                byStatus={overview.by_status}
                current={query.get("status") ?? ""}
                label="Pipeline summary"
              />
            </div>
          ) : null}
          {attention ? (
            <section className="due-strip" aria-labelledby="due-title">
              <h2 id="due-title">Coming up</h2>
              <Agenda overview={overview} now={now} limit={6} />
            </section>
          ) : null}

          <form className="toolbar-line" role="search" aria-label="Filter applications">
            <input type="hidden" name="view" value={view} />
            {view === "timeline" && what ? <input type="hidden" name="what" value={what} /> : null}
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
              <Link className="small" href={`/applications?view=${view}`}>
                Clear
              </Link>
            ) : null}
            <div className="toolbar-line__end row">
              <p className="muted small" role="status">
                {feed ? `${feed.total} entries` : `${page.total} shown`}
              </p>
              <nav aria-label="View" className="segmented">
                <Link href={viewHref("board")} aria-current={view === "board" ? "page" : undefined}>
                  Board
                </Link>
                <Link href={viewHref("list")} aria-current={view === "list" ? "page" : undefined}>
                  List
                </Link>
                <Link
                  href={viewHref("timeline")}
                  aria-current={view === "timeline" ? "page" : undefined}
                >
                  Timeline
                </Link>
                {overview.archived || view === "archived" ? (
                  <Link
                    href={viewHref("archived")}
                    aria-current={view === "archived" ? "page" : undefined}
                  >
                    Archived <span className="num">{overview.archived}</span>
                  </Link>
                ) : null}
              </nav>
            </div>
          </form>
          {feed ? (
            <ActivityFeed
              page={feed}
              from={from}
              size={FEED}
              what={what}
              href={(next) => {
                const link = new URLSearchParams(viewHref("timeline").split("?")[1]);
                if (next.what) link.set("what", next.what);
                if (next.from) link.set("from", String(next.from));
                return `/applications?${link.toString()}`;
              }}
            />
          ) : page.items.length === 0 ? (
            <p className="notice">
              {filtered
                ? "No applications match these filters."
                : view === "archived"
                  ? "Nothing is archived."
                  : "Nothing is in progress. Archived applications keep their history."}
            </p>
          ) : (
            <ApplicationPipeline
              items={page.items}
              view={view === "board" ? "board" : "list"}
              now={now.toISOString()}
            />
          )}
        </div>
      )}
    </>
  );
}
