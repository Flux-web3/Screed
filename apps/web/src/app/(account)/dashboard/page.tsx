import Link from "next/link";
import { redirect } from "next/navigation";

import { Funnel } from "@/components/Funnel";
import { Icon } from "@/components/Icon";
import { JobCard } from "@/components/JobCard";
import { MatchBadge } from "@/components/MatchPanel";
import { EmptyState } from "@/components/States";
import { DateLeaf, HexProgress, Meter, PageHead, Panel, Stage, Tick } from "@/components/ui";
import { me } from "@/lib/api/server";
import { formatDate, formatDateTime } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import { nextActions } from "@/lib/next-actions";
import { setupProgress, setupSteps } from "@/lib/onboarding";
import type { Completeness } from "@/lib/profile";
import { progressText } from "@/lib/prep";
import type { RawParams } from "@/lib/search";

export const metadata = { title: "Dashboard" };

const MATCH_PARAMS = ["preference_id", "sort", "category", "min_score", "cursor"];

/** A panel that fails must not take the page with it: null means "could not load". */
const soft = <T,>(work: Promise<T>): Promise<T | null> => work.catch(() => null);

export default async function DashboardPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/dashboard");
  // Links to filtered recommendations from before they moved keep working.
  const old = new URLSearchParams();
  for (const [key, value] of Object.entries(await searchParams))
    if (MATCH_PARAMS.includes(key)) for (const v of [value ?? []].flat()) old.append(key, v);
  if (old.size) redirect(`/matches?${old.toString()}`);

  const [preferences, profile, applications, prep, saved] = await Promise.all([
    soft(me.preferences()),
    soft(me.profileOverview()),
    soft(me.applicationOverview()),
    soft(me.prep()),
    soft(me.saved(new URLSearchParams({ limit: "4" }))),
  ]);
  const target = preferences?.find((p) => p.is_default) ?? preferences?.[0] ?? null;
  const matches = target
    ? await soft(
        me.recommendations(
          new URLSearchParams({ preference_id: target.id, sort: "score", limit: "4" }),
        ),
      )
    : null;

  const now = new Date();
  const completeness = profile ? (profile.completeness as unknown as Completeness) : null;
  const setup = completeness
    ? setupSteps({ sections: completeness.sections, resumes: 0, alertsOn: false }).filter(
        (s) => !s.optional,
      )
    : null;
  const progress = setup ? setupProgress(setup) : null;
  const actions = nextActions({
    applications,
    prep,
    profile,
    matching: matches?.matching ?? target?.matching ?? null,
    hasPreferences: preferences === null || preferences.length > 0,
    topMatch: matches?.items[0] ?? null,
    now,
  });
  const [lead, ...more] = actions;
  const failed = [preferences, profile, applications, prep, saved].some((part) => part === null);

  return (
    <>
      <PageHead
        title="Dashboard"
        lede="Your search at a glance, and the most useful thing to do next."
        actions={
          <Link className="button button--secondary" href="/jobs">
            Search jobs
          </Link>
        }
      />
      {failed ? (
        <p className="notice notice--error" role="alert">
          Part of your dashboard could not be loaded. Reload the page to try again.
        </p>
      ) : null}
      <div className="dash">
        <div className="dash__col">
          <section className="next" aria-labelledby="next-title">
            <h2 id="next-title">Next step</h2>
            {lead ? (
              <div className="next__lead">
                <div>
                  <p className="next__title">{lead.title}</p>
                  <p>{lead.detail}</p>
                </div>
                <Link className="button" href={lead.href}>
                  {lead.cta}
                </Link>
              </div>
            ) : (
              <div className="next__lead">
                <div>
                  <p className="next__title">You are up to date</p>
                  <p>No interviews, follow-ups or profile gaps are waiting for you.</p>
                </div>
                <Link className="button" href="/jobs">
                  Search jobs
                </Link>
              </div>
            )}
            {more.length ? (
              <ul className="next__more" aria-label="After that">
                {more.slice(0, 3).map((action) => (
                  <li key={action.key}>
                    <Link href={action.href}>
                      {action.title}
                      <Icon name="chevron" small />
                    </Link>
                  </li>
                ))}
              </ul>
            ) : null}
          </section>

          <Panel
            title="Applications"
            id="pipeline-title"
            action={<Link href="/applications">Open pipeline</Link>}
          >
            {applications === null ? (
              <Unavailable />
            ) : applications.total === 0 ? (
              <p className="muted">
                Nothing tracked yet. Open a job and choose “Track application”, or{" "}
                <Link href="/applications">add one you made elsewhere</Link>.
              </p>
            ) : (
              <Funnel byStatus={applications.by_status} />
            )}
          </Panel>

          <section className="stack stack--tight" aria-labelledby="matches-title">
            <div className="section-head">
              <h2 id="matches-title">Best matches</h2>
              {matches?.items.length ? <Link href="/matches">All matches</Link> : null}
            </div>
            {preferences && !preferences.length ? (
              <EmptyState title="Tell SCREED what you are looking for">
                <p>
                  Create a preference profile and SCREED will rank open jobs against it and explain
                  every match.
                </p>
                <Link className="button" href="/preferences">
                  Create a preference profile
                </Link>
              </EmptyState>
            ) : matches === null ? (
              <Unavailable />
            ) : matches.items.length ? (
              <ul className="list-plain job-list">
                {matches.items.map((match) => (
                  <li key={match.job.id}>
                    <JobCard
                      job={match.job}
                      now={now}
                      match={<MatchBadge score={match.score} category={match.category} />}
                    />
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState title="No matches yet">
                <p>
                  {matches.matching.status === "never_calculated"
                    ? "Your matches have not been calculated yet."
                    : "No open jobs match your preferences right now."}
                </p>
                <Link className="button button--secondary" href="/matches">
                  Open matches
                </Link>
              </EmptyState>
            )}
          </section>
        </div>

        <div className="dash__col">
          {setup && progress && !progress.complete ? (
            <Panel title="Finish setting up" id="setup-title">
              <Meter
                label="Setup"
                value={progress.done}
                max={progress.total}
                text={`${progress.done} of ${progress.total} steps done`}
              />
              <ul className="checklist">
                {setup.map((step) => (
                  <li key={step.key} className="with-tick">
                    <Tick status={step.done ? "done" : "missing"} />
                    <span className={step.done ? "muted" : undefined}>
                      {step.label}
                      <span className="visually-hidden">{step.done ? " (done)" : " (to do)"}</span>
                    </span>
                  </li>
                ))}
              </ul>
              <Link className="button button--secondary" href="/onboarding">
                Continue setup
              </Link>
            </Panel>
          ) : null}

          <Panel
            title="Upcoming interviews"
            id="interviews-title"
            action={<Link href="/prep">Preparation</Link>}
          >
            {applications === null ? (
              <Unavailable />
            ) : applications.upcoming_interviews.length ? (
              <ul className="rows">
                {applications.upcoming_interviews.slice(0, 3).map((interview) => {
                  const plan = prep?.plans.find(
                    (p) => p.application_id === interview.application_id,
                  );
                  return (
                    <li key={interview.id} className="with-when">
                      <DateLeaf iso={interview.scheduled_at} />
                      <div>
                        <Link
                          className="item__title"
                          href={
                            plan ? `/prep/${plan.id}` : `/applications/${interview.application_id}`
                          }
                        >
                          {interview.company_name}
                        </Link>
                        <p className="small muted">
                          {interview.job_title}, {formatDateTime(interview.scheduled_at)}
                        </p>
                        {plan ? <p className="small muted">{progressText(plan.progress)}</p> : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="small muted">
                None scheduled. Add interview dates to an application and they appear here.
              </p>
            )}
          </Panel>

          {completeness ? (
            <Panel
              title="Profile"
              id="profile-title"
              action={<Link href="/profile">Open profile</Link>}
            >
              <div className="score-row">
                <HexProgress
                  value={completeness.score}
                  label={`Profile ${completeness.score} percent complete`}
                  size={76}
                >
                  {completeness.score}%
                </HexProgress>
                <p className="small muted">
                  {completeness.improvements.length
                    ? "The more complete your profile, the more requirements SCREED can check for you."
                    : "Every section is complete."}
                </p>
              </div>
              {completeness.improvements.length ? (
                <ul className="rows small">
                  {completeness.improvements.slice(0, 3).map((item) => (
                    <li key={item.label}>
                      <Link href={item.action}>{item.label}</Link>
                      <div className="muted">{item.detail}</div>
                    </li>
                  ))}
                </ul>
              ) : null}
            </Panel>
          ) : null}

          <Panel
            title="Saved jobs"
            id="saved-title"
            action={saved?.items.length ? <Link href="/saved">All saved</Link> : undefined}
          >
            {saved === null ? (
              <Unavailable />
            ) : saved.items.length ? (
              <ul className="rows small">
                {saved.items.map(({ job }) => (
                  <li key={job.id}>
                    <Link className="item__title" href={`/jobs/${job.id}`}>
                      {job.title}
                    </Link>
                    <div className="muted">
                      {[job.company?.name, job.status === "closed" ? "closed" : null]
                        .filter(Boolean)
                        .join(", ")}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="small muted">Jobs you save while browsing are kept here.</p>
            )}
          </Panel>

          {applications?.recently_updated.length ? (
            <Panel title="Recent activity" id="recent-title">
              <ul className="rows small">
                {applications.recently_updated.slice(0, 4).map((app) => (
                  <li key={app.id} className="item">
                    <div className="item__main">
                      <Link className="item__title" href={`/applications/${app.id}`}>
                        {app.job_title}
                      </Link>
                      <span className="muted">
                        {app.company_name}, updated {formatDate(app.updated_at)}
                      </span>
                    </div>
                    <Stage status={app.status} />
                  </li>
                ))}
              </ul>
            </Panel>
          ) : null}
        </div>
      </div>
    </>
  );
}

function Unavailable() {
  return <p className="small muted">This could not be loaded.</p>;
}
