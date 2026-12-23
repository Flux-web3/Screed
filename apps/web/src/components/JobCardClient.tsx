"use client";

import type { ReactNode } from "react";

import type { JobSummary } from "@/lib/api/types";

import { JobCard } from "./JobCard";

/** JobCard for client components (dates passed as strings across the boundary). */
export function JobCardClient({
  job,
  now,
  children,
  actions,
}: {
  job: JobSummary;
  now: string;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <JobCard job={job} now={new Date(now)} actions={actions}>
      {children}
    </JobCard>
  );
}
