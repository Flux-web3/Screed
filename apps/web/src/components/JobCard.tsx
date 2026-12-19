import Link from "next/link";
import type { ReactNode } from "react";

import type { JobSummary } from "@/lib/api/types";
import { freshness } from "@/lib/format";

import { JobFacts } from "./JobFacts";
import { SyntheticBadge } from "./SyntheticBadge";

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
      <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
        <div>
          <Heading id={`job-${job.id}`} style={{ fontSize: "1.1rem" }}>
            <Link href={`/jobs/${job.id}`}>{job.title}</Link>
          </Heading>
          {job.company ? (
            <div>
              <Link href={`/companies/${job.company.id}`}>{job.company.name}</Link>
            </div>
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
      {posted ? (
        <p className="small muted" style={{ marginTop: 8 }}>
          {posted}
        </p>
      ) : null}
      {children}
    </article>
  );
}
