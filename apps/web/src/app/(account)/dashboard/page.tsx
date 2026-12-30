import Link from "next/link";
import { redirect } from "next/navigation";

import { Agenda } from "@/components/Agenda";
import { CareerMap } from "@/components/CareerMap";
import { Icon } from "@/components/Icon";
import { HideableJob, HideJobButton, HideJobs } from "@/components/HideJobs";
import { JobCard } from "@/components/JobCard";
import { MatchBadge } from "@/components/MatchPanel";
import { SaveJobButton } from "@/components/SaveJobButton";
import { StageStrip } from "@/components/StageStrip";
import { EmptyState } from "@/components/States";
import { Meter, PageHead, Panel, Stage } from "@/components/ui";
import { When } from "@/components/When";
import { me } from "@/lib/api/server";
import { isOffered } from "@/lib/availability";
import { careerMap } from "@/lib/career-map";
import { formatDate } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import { nextActions, type NextAction } from "@/lib/next-actions";
import { setupProgress, setupSteps } from "@/lib/onboarding";
import type { Completeness } from "@/lib/profile";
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
  await requireLinkedAccount("/dashboard", searchParams);
  // Links to filtered recommendations from before they moved keep working.
  const old = new URLSearchParams();
  for (const [key, value] of Object.entries(await searchParams))
    if (MATCH_PARAMS.includes(key)) for (const v of [value ?? []].flat()) old.append(key, v);
  if (old.size) redirect(`/matches?${old.toString()}`);

  const [preferences, profile, applications, prep, saved, documents] = await Promise.all([
    soft(me.preferences()),
    soft(me.profileOverview()),
    soft(me.applicationOverview()),
    soft(me.prep()),
    soft(me.saved(new URLSearchParams({ limit: "100" }))),
    soft(me.documents()),
  ]);
  const target = preferences?.find((p) => p.is_default) ?? preferences?.[0] ?? null;
  const matches = target
    ? await soft(
        me.recommendations(
          new URLSearchParams({
            preference_id: target.id,
            sort: "score",
            limit: "4",
            wanted: "true",
          }),
        ),
      )
    : null;

  const savedIds = new Set(saved?.items.map(({ job }) => job.id));
  const now = new Date();
  const completeness = profile ? (profile.completeness as unknown as Completeness) : null;
  const setup = completeness
    ? setupSteps({ sections: completeness.sections, resumes: 0, alertsOn: false }).filter(
        (s) => !s.optional,
      )
    : null;
  const progress = setup ? setupProgress(setup) : null;
  const nextSetup = setup?.find((s) => !s.done);
  const [lead, ...more] = nextActions({
    applications,
    prep,
    profile,
    matching: matches?.matching ?? target?.matching ?? null,
    hasPreferences: preferences === null || preferences.length > 0,
    topMatch: matches?.items[0] ?? null,
    now,
  });
  const failed = [preferences, profile, applications, prep, saved, documents].some(
    (part) => part === null,
  );

  return (
    <>
      <PageHead
        title="Dashboard"
        actions={
          <>
            <Link className="button button--secondary wide-only" href="/jobs">
              Search jobs
            </Link>
            <Link className="button button--secondary wide-only" href="/applications/new">
              Add application
            </Link>
          </>
        }
      />
      {failed ? (
        <p className="notice notice--error" role="alert">
          Part of your dashboard could not be loaded. Reload the page to try again.
        </p>
      ) : null}
      <div className="dash">
        <section className="next" aria-labelledby="next-title">
          <div className="next__lead">
            <div>
              <h2 id="next-title">Next step</h2>
              <p className="next__title">{lead ? lead.title : "You are up to date"}</p>
              <p className="muted">
                {lead ? (
                  <ActionDetail action={lead} />
                ) : (
                  "No interviews, follow-ups or profile gaps are waiting for you."
                )}
              </p>
            </div>
            <Link className="button" href={lead ? lead.href : "/jobs"}>
              {lead ? lead.cta : "Search jobs"}
            </Link>
          </div>
          {more.length ? (
            <ol className="next__more" aria-label="After that">
              {more.slice(0, 3).map((action) => (
                <li key={action.key}>
                  <Link href={action.href}>
                    <span>{action.title}</span>
                    <Icon name="chevron" small />
                  </Link>
                </li>
              ))}
            </ol>
          ) : null}
        </section>

        <div className="dash__main">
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
              <StageStrip byStatus={applications.by_status} />
            )}
          </Panel>

          <section className="panel" aria-labelledby="matches-title">
            <div className="section-head">
              <h2 id="matches-title">Best matches</h2>
              {matches?.items.length ? <Link href="/matches">All matches</Link> : null}
            </div>
            <HideJobs>
              {preferences && !preferences.length ? (
                <EmptyState title="Tell SCREED what you are looking for">
                  <p>
                    Create a preference profile and SCREED will rank open jobs against it and
                    explain every match.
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
                    <HideableJob key={match.job.id} job={match.job}>
                      <JobCard
                        job={match.job}
                        now={now}
                        compact
                        match={<MatchBadge score={match.score} category={match.category} />}
                        actions={
                          <>
                            <SaveJobButton
                              jobId={match.job.id}
                              initiallySaved={savedIds.has(match.job.id)}
                            />
                            <HideJobButton jobId={match.job.id} title={match.job.title} />
                          </>
                        }
                      />
                    </HideableJob>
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
            </HideJobs>
          </section>
        </div>

        <aside className="dash__side" aria-label="Schedule and progress">
          <Panel title="Coming up" id="agenda-title">
            {applications === null ? (
              <Unavailable />
            ) : (
              <Agenda overview={applications} prep={prep} now={now} limit={4} />
            )}
          </Panel>

          {setup && progress && !progress.complete ? (
            <Panel title="Finish setting up" id="setup-title">
              <Meter
                label="Setup"
                value={progress.done}
                max={progress.total}
                text={`${progress.done} of ${progress.total} steps done`}
                hideLabel
              />
              <p className="small muted">
                {progress.done} of {progress.total} steps done
              </p>
              {nextSetup ? <p className="small">Next: {nextSetup.title}.</p> : null}
              <Link className="button button--secondary button--small" href="/onboarding">
                Continue setup
              </Link>
            </Panel>
          ) : null}

          <CareerMap areas={careerMap({ completeness, documents, applications, prep })} />

          {saved?.items.length ? (
            <Panel
              title="Saved jobs"
              id="saved-title"
              fold
              action={<Link href="/saved">All saved</Link>}
            >
              <ul className="rows small">
                {saved.items.slice(0, 4).map(({ job }) => (
                  <li key={job.id}>
                    <Link className="item__title" href={`/jobs/${job.id}`}>
                      {job.title}
                    </Link>
                    <div className="muted">
                      {[job.company?.name, isOffered(job) ? null : "no longer active"]
                        .filter(Boolean)
                        .join(", ")}
                    </div>
                  </li>
                ))}
              </ul>
            </Panel>
          ) : null}

          {applications?.recently_updated.length ? (
            <Panel title="Recent activity" id="recent-title" fold>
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
        </aside>
      </div>
    </>
  );
}

function ActionDetail({ action }: { action: NextAction }) {
  return (
    <>
      {action.at ? (
        <>
          {action.overdue ? "Due " : null}
          <When mid={action.overdue} iso={action.at} />.{" "}
        </>
      ) : null}
      {action.detail}
    </>
  );
}

function Unavailable() {
  return <p className="small muted">This could not be loaded.</p>;
}
