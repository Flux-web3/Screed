import Link from "next/link";
import type { ReactNode } from "react";

import type { JobSummary } from "@/lib/api/types";
import { freshness } from "@/lib/format";

import { JobFacts } from "./JobFacts";
import { SourceCredit } from "./SourceCredit";
import { SyntheticBadge } from "./SyntheticBadge";

function monogram(name: string | undefined): string {
  const letters = (name ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase() ?? "");
  return letters.join("") || "•";
}

/** One job, built to be scanned: who, what, where, the stated facts, then actions. */
export function JobCard({
  job,
  now,
  children,
  headingLevel = 3,
}: {
  job: JobSummary;
  now: Date;
  children?: ReactNode;
  headingLevel?: 2 | 3;
}) {
  const Heading = headingLevel === 2 ? "h2" : "h3";
  const posted = freshness(job.published_at, now);
  return (
    <article className="card job-card" aria-labelledby={`job-${job.id}`}>
      <div className="job-card__head">
        <span className="job-card__logo" aria-hidden="true">
          {monogram(job.company?.name)}
        </span>
        <div>
          <Heading id={`job-${job.id}`} className="job-card__title">
            <Link href={`/jobs/${job.id}`}>{job.title}</Link>
          </Heading>
          {job.company ? (
            <p className="job-card__company">
              <Link href={`/companies/${job.company.id}`}>{job.company.name}</Link>
            </p>
          ) : null}
        </div>
        <div className="row">
          {job.is_synthetic ? <SyntheticBadge /> : null}
          {job.status !== "open" ? (
            <span className="badge badge--closed">
              {job.status === "closed" ? "Closed" : "May be closed"}
            </span>
          ) : null}
        </div>
      </div>
      <JobFacts job={job} />
      {job.skills.length ? (
        <ul className="tags" aria-label="Skills">
          {job.skills.slice(0, 6).map((skill) => (
            <li key={skill} className="tag">
              {skill}
            </li>
          ))}
        </ul>
      ) : null}
      {posted || children || job.source_credit ? (
        <div className="job-card__foot">
          <span className="small muted">
            {posted}
            {posted && job.source_credit ? " · " : null}
            <SourceCredit credit={job.source_credit} />
          </span>
          {children ? <div className="row">{children}</div> : null}
        </div>
      ) : null}
    </article>
  );
}
