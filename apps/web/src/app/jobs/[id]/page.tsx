import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Fragment, cache } from "react";

import { monogram } from "@/components/JobCard";
import { JobFacts } from "@/components/JobFacts";
import { ApplyPanel } from "@/components/ApplyPanel";
import { ShareJobButton } from "@/components/ShareJobButton";
import { setupLeft } from "@/lib/onboarding";
import { CareerFitPanel } from "@/components/CareerFitPanel";
import type { CareerFit } from "@/lib/profile";
import { CountApplyClicks } from "@/components/CountApplyClicks";
import { HideJobToggle } from "@/components/HideJobToggle";
import { Icon } from "@/components/Icon";
import { MatchPanel } from "@/components/MatchPanel";
import { NativeAction } from "@/components/NativeAction";
import { NotInterestedButton } from "@/components/NotInterestedButton";
import { Pop } from "@/components/Pop";
import { RecordView } from "@/components/RecordView";
import { ReportJobButton } from "@/components/ReportJobButton";
import { SaveJobButton } from "@/components/SaveJobButton";
import { PrepStartButton } from "@/components/PrepStartButton";
import { TrackApplicationButton } from "@/components/TrackApplicationButton";
import { SyntheticBadge } from "@/components/SyntheticBadge";
import { apiJson, capabilities, getJob, me, sessionToken } from "@/lib/api/server";
import { ApiError } from "@/lib/api/errors";
import type { CareerDocument, JobApplicationStatus, JobDetail, MatchDetail } from "@/lib/api/types";
import { isOffered } from "@/lib/availability";
import { siteUrl } from "@/lib/config";
import { JOB_FUNCTION_LABELS, formatDate, freshness, label } from "@/lib/format";
import { jobPostingJsonLd, jsonLdScript } from "@/lib/jsonld";

type Props = { params: Promise<{ id: string }> };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const loadJob = cache(async (id: string): Promise<JobDetail | null> => {
  if (!UUID.test(id)) return null;
  try {
    return await getJob(id);
  } catch (caught) {
    if (caught instanceof ApiError && (caught.status === 404 || caught.status === 422)) return null;
    throw caught;
  }
});

/** The advert's own words for a fact, as they were read when the job was imported. */
function Quoted({ job, field }: { job: JobDetail; field: string }) {
  const text = (job.field_provenance[field] as { text?: string } | undefined)?.text;
  return text ? <span className="small muted"> The advert says: “{text}”</span> : null;
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id } = await params;
  const job = await loadJob(id);
  if (!job) return { title: "Job not found", robots: { index: false } };
  const company = job.company ? ` at ${job.company.name}` : "";
  return {
    title: `${job.title}${company}`,
    description: job.description?.slice(0, 160) ?? undefined,
    alternates: { canonical: `/jobs/${job.id}` },
    // Synthetic test data and jobs that are no longer offered are never offered to search engines.
    robots: job.is_synthetic || !isOffered(job) ? { index: false, follow: false } : undefined,
  };
}

async function savedState(jobId: string): Promise<{
  signedIn: boolean;
  saved: boolean;
  hidden: boolean;
  unwanted: boolean;
  match: MatchDetail | null;
  application: JobApplicationStatus | null;
  fit: CareerFit | null;
  setup: { done: number; total: number } | null;
  documents: CareerDocument[];
}> {
  const token = await sessionToken();
  if (!token)
    return {
      signedIn: false,
      saved: false,
      hidden: false,
      unwanted: false,
      match: null,
      application: null,
      fit: null,
      setup: null,
      documents: [],
    };
  const [saved, hidden, unwanted, match, applications, fit, setup] = await Promise.all([
    apiJson(`/v1/me/saved-jobs/${jobId}`, { token })
      .then(() => true)
      .catch(() => false),
    me.isHidden(jobId).catch(() => false),
    me.isNotInterested(jobId).catch(() => false),
    me.match(jobId).catch(() => null),
    me.applicationsForJobs([jobId]).catch(() => [] as JobApplicationStatus[]),
    me.careerFit(jobId).catch(() => null),
    // Nobody is kept from applying because this could not be read.
    me
      .completeness()
      .then((c) => setupLeft(c.sections))
      .catch(() => null),
  ]);
  const application = applications[0] ?? null;
  return {
    signedIn: true,
    saved,
    hidden,
    unwanted,
    match,
    application,
    fit,
    setup,
    documents: application ? await me.documents(application.application_id).catch(() => []) : [],
  };
}

export default async function JobPage({ params }: Props) {
  const { id } = await params;
  const job = await loadJob(id);
  if (!job) notFound();
  const [state, caps] = await Promise.all([savedState(job.id), capabilities()]);
  const { signedIn, saved, hidden, unwanted, match, application, fit, setup, documents } = state;
  const bot = caps?.telegram_bot_username?.replace(/^@/, "");
  // Opens the job in SCREED on Telegram. It says nothing about who shares it.
  const shareUrl = bot ? `https://t.me/${bot}?start=job_${job.id}` : `${siteUrl()}/jobs/${job.id}`;
  const jsonLd = jobPostingJsonLd(job, `${siteUrl()}/jobs/${job.id}`);
  const posted = freshness(job.published_at, new Date());
  const offered = isOffered(job);
  const presentListings = job.listings.filter((listing) => !listing.missing_since);
  const followApply = presentListings.some(
    (listing) => listing.original_url === job.apply_url && listing.follow_links,
  );
  const applyRel = `noopener noreferrer${followApply ? "" : " nofollow"}`;
  const advert = presentListings.find((listing) => listing.original_url === job.apply_url);
  const advertAt = advert?.source_name ?? "the original site";
  return (
    <article aria-labelledby="job-title">
      {jsonLd ? (
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: jsonLdScript(jsonLd) }}
        />
      ) : null}
      <CountApplyClicks jobId={job.id} />
      <header className="job-hero">
        <div className="row row--between">
          <p className="crumbs">
            <Link href="/jobs">All jobs</Link>
          </p>
          <ShareJobButton
            url={shareUrl}
            text={`${job.title}${job.company ? ` at ${job.company.name}` : ""}`}
          />
        </div>
        <div className="job-hero__title">
          <span className="monogram" aria-hidden="true">
            {monogram(job.company?.name)}
          </span>
          <div className="stack stack--tight">
            <h1 id="job-title">{job.title}</h1>
            <p className="row">
              {job.company ? (
                <Link href={`/companies/${job.company.id}`}>{job.company.name}</Link>
              ) : null}
              {posted ? <span className="small muted">{posted}</span> : null}
            </p>
            <JobFacts job={job} />
            {job.is_synthetic ? <SyntheticBadge /> : null}
            {signedIn ? (
              <p className="row">
                <NotInterestedButton jobId={job.id} marked={unwanted} className="job-card__mark" />
              </p>
            ) : null}
            {signedIn ? <RecordView jobId={job.id} /> : null}
          </div>
        </div>
        {job.status !== "open" || !offered ? (
          <p className="notice notice--warning" role="status">
            {job.availability === "closed"
              ? `This job is closed${job.closed_at ? ` (since ${formatDate(job.closed_at)})` : ""}. It is shown for reference only.`
              : job.availability === "aged_out" && job.published_at
                ? `This job is no longer active on SCREED: it was first published on ${formatDate(job.published_at)}, more than 30 days ago. It is shown for reference only.`
                : !offered
                  ? "This job is no longer active on SCREED: its publication date is not known. It is shown for reference only."
                  : "This listing has not been re-confirmed recently and may be closed."}
          </p>
        ) : null}
        {offered && job.recruiting_since ? (
          <p className="notice">
            {job.company?.name ?? "This employer"} started recruiting again on{" "}
            {formatDate(job.recruiting_since)}.
            {job.published_at
              ? ` The advert was first published on ${formatDate(job.published_at)}.`
              : null}
          </p>
        ) : null}
        {offered && job.open_confirmed_at ? (
          <p className="notice">
            {job.company?.name ?? "This employer"} confirmed on {formatDate(job.open_confirmed_at)}{" "}
            that applications are open.
          </p>
        ) : null}
        {offered && job.earlier_posting_closed_at ? (
          <p className="notice">
            {job.company?.name ?? "This employer"} listed a job with this title before, until{" "}
            {formatDate(job.earlier_posting_closed_at)}. This may be the same vacancy posted again.
          </p>
        ) : null}
        {signedIn ? (
          <div aria-live="polite">
            {hidden ? (
              <p className="notice">
                You hid this job. It stays out of your search, matches and alerts.{" "}
                <Link href="/hidden">See your hidden jobs</Link>
              </p>
            ) : null}
            {unwanted ? (
              <p className="notice">
                You marked this job “Not interested”. SCREED no longer recommends it or alerts you
                about it. <Link href="/not-interested">See all of them</Link>
              </p>
            ) : null}
          </div>
        ) : null}
      </header>

      <div className="job-bar" role="group" aria-label="Actions for this job">
        {job.apply_url && offered && setup ? (
          <Link id="job-apply" className="button" href={`/onboarding?job=${job.id}`}>
            <span>
              Apply<span className="job-bar__long"> after finishing your profile</span>
            </span>
          </Link>
        ) : job.apply_url && offered ? (
          <a
            id="job-apply"
            className="button"
            href={job.apply_url}
            target="_blank"
            rel={applyRel}
            data-advert-source={advert?.source_key}
          >
            <span>
              Apply<span className="job-bar__long"> on the original posting</span>
              <span className="visually-hidden"> (opens in a new tab)</span>
            </span>
          </a>
        ) : null}
        {job.apply_url && offered ? (
          <NativeAction
            key={String(setup === null)}
            target="job-apply"
            text={setup ? "Finish your profile to apply" : "Apply on the original posting"}
          />
        ) : null}
        {signedIn ? (
          <>
            <SaveJobButton jobId={job.id} initiallySaved={saved} />
            <TrackApplicationButton jobId={job.id} existing={application} />
            <PrepStartButton
              className="button button--secondary wide-only"
              target={
                application ? { application_id: application.application_id } : { job_id: job.id }
              }
            />
            <HideJobToggle
              jobId={job.id}
              hidden={hidden}
              className="button button--secondary wide-only"
            />
            <Pop
              className="pop--end"
              panelClassName="menu"
              label={
                <>
                  <span className="job-bar__long">More</span>
                  <Icon name="dots" />
                  <span className="visually-hidden">actions</span>
                </>
              }
            >
              <PrepStartButton
                className="button button--ghost button--small narrow-only"
                target={
                  application ? { application_id: application.application_id } : { job_id: job.id }
                }
              />
              <HideJobToggle
                jobId={job.id}
                hidden={hidden}
                className="button button--ghost button--small narrow-only"
              />
              <ReportJobButton jobId={job.id} />
            </Pop>
          </>
        ) : (
          <Link className="button button--secondary" href={`/login?next=/jobs/${job.id}`}>
            Sign in to save this job
          </Link>
        )}
      </div>

      {signedIn && job.apply_url && offered ? (
        <ApplyPanel jobId={job.id} application={application} documents={documents} setup={setup} />
      ) : null}

      <div className="job-layout" data-fit={Boolean(match || fit)}>
        {match || fit ? (
          <aside className="job-layout__fit" aria-label="How this job fits you">
            {match ? <MatchPanel match={match} /> : null}
            {fit ? <CareerFitPanel fit={fit} /> : null}
          </aside>
        ) : null}
        <div className="prose measure-body job-layout__text">
          {job.description ? (
            <section aria-labelledby="desc" className="prose">
              <h2 id="desc">Description</h2>
              <p className="description">{job.description}</p>
              {job.description_is_extract && job.apply_url ? (
                <p className="muted">
                  This is only the start.{" "}
                  <a
                    href={job.apply_url}
                    target="_blank"
                    rel={applyRel}
                    data-advert-source={advert?.source_key}
                  >
                    Read the full advert on {advertAt}
                  </a>
                </p>
              ) : null}
            </section>
          ) : job.apply_url && offered ? (
            <p>
              <a
                href={job.apply_url}
                target="_blank"
                rel={applyRel}
                data-advert-source={advert?.source_key}
              >
                Read the full advert on {advertAt}
              </a>
            </p>
          ) : (
            <p className="muted">There is no description.</p>
          )}
          {[
            ["Responsibilities", job.responsibilities],
            ["Required qualifications", job.required_qualifications],
            ["Preferred qualifications", job.preferred_qualifications],
          ].map(([title, items]) =>
            (items as string[]).length ? (
              <section key={title as string} className="prose">
                <h2>{title as string}</h2>
                <ul>
                  {(items as string[]).map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </section>
            ) : null,
          )}
        </div>
        <aside className="stack job-layout__facts" aria-label="Job summary">
          <section className="panel">
            <h2>Details</h2>
            <dl className="deflist">
              {label(JOB_FUNCTION_LABELS, job.job_function) ? (
                <>
                  <dt>Function</dt>
                  <dd>{label(JOB_FUNCTION_LABELS, job.job_function)}</dd>
                </>
              ) : null}
              {job.skills.length ? (
                <>
                  <dt>Skills</dt>
                  <dd>{job.skills.join(", ")}</dd>
                </>
              ) : null}
              {(
                [
                  ["Visa sponsorship", "visa_sponsorship"],
                  ["Relocation help", "relocation_support"],
                ] as const
              ).map(([name, key]) =>
                job[key] ? (
                  <Fragment key={key}>
                    <dt>{name}</dt>
                    <dd>
                      {job[key] === "offered" ? "Offered." : "Not offered."}
                      <Quoted job={job} field={key} />
                    </dd>
                  </Fragment>
                ) : null,
              )}
              {job.remote_eligibility?.scope === "unspecified" ? (
                <>
                  <dt>Who can apply</dt>
                  <dd>{job.remote_eligibility.summary}</dd>
                </>
              ) : null}
              {job.last_verified_at ? (
                <>
                  <dt>Last confirmed at source</dt>
                  <dd>{formatDate(job.last_verified_at)}</dd>
                </>
              ) : null}
            </dl>
          </section>
          {presentListings.length ? (
            <section className="panel">
              <h2>Sources</h2>
              <ul className="list-plain stack stack--tight">
                {presentListings.map((listing) => (
                  <li key={`${listing.source_key}-${listing.original_url}`}>
                    <a
                      href={listing.original_url}
                      target="_blank"
                      data-advert-source={listing.source_key}
                      // Some providers require followed links as a condition of use.
                      rel={`noopener noreferrer${listing.follow_links ? "" : " nofollow"}`}
                    >
                      {listing.source_name}
                    </a>
                    {listing.attribution ? (
                      <div className="small muted">
                        {listing.attribution_url ? (
                          <a
                            href={listing.attribution_url}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {listing.attribution}
                          </a>
                        ) : (
                          listing.attribution
                        )}
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </aside>
      </div>
    </article>
  );
}
