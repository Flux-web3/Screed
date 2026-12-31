"use client";

import type { JobApplicationStatus, SavedJobOut } from "@/lib/api/types";
import { formatDate } from "@/lib/format";

import { JobCardClient } from "./JobCardClient";
import { SaveJobButton } from "./SaveJobButton";
import { TrackApplicationButton } from "./TrackApplicationButton";

/** Saved jobs, including those no longer offered (kept as history). */
export function SavedJobsList({
  items,
  now,
  applications = {},
}: {
  items: SavedJobOut[];
  now: string;
  applications?: Record<string, JobApplicationStatus>;
}) {
  return (
    <div className="stack">
      <p className="muted" role="status">
        {items.length} saved job{items.length === 1 ? "" : "s"} on this page.
      </p>
      <ul className="list-plain job-list">
        {items.map((item) => (
          <li key={item.job.id}>
            <JobCardClient
              job={item.job}
              now={now}
              actions={
                <>
                  <SaveJobButton jobId={item.job.id} initiallySaved />
                  <TrackApplicationButton
                    jobId={item.job.id}
                    fromSaved
                    existing={applications[item.job.id] ?? null}
                  />
                </>
              }
            >
              <p className="small muted">Saved {formatDate(item.saved_at)}</p>
            </JobCardClient>
          </li>
        ))}
      </ul>
    </div>
  );
}
