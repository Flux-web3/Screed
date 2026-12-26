"use client";

import { useMemo, useState } from "react";

import type { JobApplicationStatus, SavedJobOut } from "@/lib/api/types";
import { isOffered } from "@/lib/availability";
import { formatDate } from "@/lib/format";

import { JobCardClient } from "./JobCardClient";
import { SaveJobButton } from "./SaveJobButton";
import { TrackApplicationButton } from "./TrackApplicationButton";

/** Saved jobs, including those no longer offered (kept as history), filterable in place. */
export function SavedJobsList({
  items,
  now,
  applications = {},
}: {
  items: SavedJobOut[];
  now: string;
  applications?: Record<string, JobApplicationStatus>;
}) {
  const [text, setText] = useState("");
  const [status, setStatus] = useState<"all" | "open" | "closed">("all");
  const visible = useMemo(() => {
    const needle = text.trim().toLowerCase();
    return items.filter((item) => {
      const open = isOffered(item.job);
      if (status === "open" && !open) return false;
      if (status === "closed" && open) return false;
      if (!needle) return true;
      return [item.job.title, item.job.company?.name, item.job.location_text, ...item.job.skills]
        .filter(Boolean)
        .some((value) => String(value).toLowerCase().includes(needle));
    });
  }, [items, text, status]);
  return (
    <div className="stack">
      <div className="toolbar" role="search" aria-label="Filter saved jobs">
        <div className="field">
          <label htmlFor="saved-filter">Filter</label>
          <input
            id="saved-filter"
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Title, company, skill"
          />
        </div>
        <div className="field">
          <label htmlFor="saved-status">Status</label>
          <select
            id="saved-status"
            value={status}
            onChange={(e) => setStatus(e.target.value as typeof status)}
          >
            <option value="all">All</option>
            <option value="open">Open</option>
            <option value="closed">Closed or no longer active</option>
          </select>
        </div>
      </div>
      <p className="muted" role="status" aria-live="polite">
        {visible.length} of {items.length} saved job{items.length === 1 ? "" : "s"} shown.
      </p>
      {visible.length ? (
        <ul className="list-plain job-list">
          {visible.map((item) => (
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
      ) : null}
    </div>
  );
}
