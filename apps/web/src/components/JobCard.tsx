import Link from "next/link";
import type { ReactNode } from "react";

import type { JobSummary } from "@/lib/api/types";
import { isOffered, unavailable } from "@/lib/availability";
import { formatDate, freshness } from "@/lib/format";

import { JobFacts } from "./JobFacts";
import { NotInterestedButton } from "./NotInterestedButton";
import { NotInterestedLabel } from "./NotInterestedLabel";
import { SourceCredit } from "./SourceCredit";
import { SyntheticBadge } from "./SyntheticBadge";
import { ViewedLabel } from "./ViewedLabel";

export function monogram(name: string | undefined): string {
  const letters = (name ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase() ?? "");
  return letters.join("") || "•";
}

/** One job as a row to scan: who, what, the stated facts, and why it is here. */
export function JobCard({
  job,
  now,
  match,
  children,
  actions,
  compact = false,
  headingLevel = 3,
}: {
  job: JobSummary;
  now: Date;
  /** The score, kept in its own column so a list can be compared at a glance. */
  match?: ReactNode;
  /** Match or fit details, shown under the job's own facts. */
  children?: ReactNode;
  actions?: ReactNode;
  /** Title and facts only, for lists that are not the point of the page. */
  compact?: boolean;
  headingLevel?: 2 | 3;
}) {
  const Heading = headingLevel === 2 ? "h2" : "h3";
  const state = unavailable(job);
  const marked = job.not_interested ?? null; // `null`: a visitor.
  const posted = freshness(job.published_at, now);
  return (
    <article className="job-card" aria-labelledby={`job-${job.id}`} data-compact={compact}>
      <span className="monogram" aria-hidden="true">
        {monogram(job.company?.name)}
      </span>
      <div className="job-card__body">
        <Heading id={`job-${job.id}`} className="job-card__title">
          <Link href={`/jobs/${job.id}`}>{job.title}</Link>
        </Heading>
        <p className="job-card__company">
          {job.company ? (
            <Link href={`/companies/${job.company.id}`}>{job.company.name}</Link>
          ) : null}
          <ViewedLabel jobId={job.id} viewed={job.viewed ?? null} />
          {marked === null ? null : <NotInterestedLabel jobId={job.id} marked={marked} />}
          {posted ? <span>{posted}</span> : null}
          {isOffered(job) && job.recruiting_since ? (
            <span>Recruiting again since {formatDate(job.recruiting_since)}</span>
          ) : null}
          {job.source_credit ? (
            <span>
              <SourceCredit credit={job.source_credit} />
            </span>
          ) : null}
        </p>
        {job.is_synthetic || state ? (
          <p className="row">
            {job.is_synthetic ? <SyntheticBadge /> : null}
            {state ? <span className="badge badge--closed">{state}</span> : null}
          </p>
        ) : null}
        <JobFacts job={job} />
        {job.skills.length && !compact ? (
          <ul className="tags" aria-label="Skills">
            {job.skills.slice(0, 6).map((skill) => (
              <li key={skill} className="tag">
                {skill}
              </li>
            ))}
          </ul>
        ) : null}
        {children}
      </div>
      {match || actions ? (
        <div className="job-card__aside">
          {match}
          {actions ? <div className="row">{actions}</div> : null}
          {actions && marked !== null ? (
            <div className="job-card__more">
              <NotInterestedButton
                jobId={job.id}
                title={job.title}
                marked={marked}
                className="job-card__mark"
              />
            </div>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}
