/**
 * Whether a job is still offered. SCREED offers a job for 30 days from the date it was first
 * published. Older ones leave search, matches and alerts, but stay with a user's saved jobs
 * and applications, where these words say why they cannot be applied to here.
 */
import type { JobSummary } from "./api/types";

type State = Pick<JobSummary, "status" | "availability">;

/** Applying, and whatever invites to it, is only for these. */
export const isOffered = (job: State): boolean => job.availability === "active";

/** The mark on a card, or `null` for a job that is open as far as anybody knows. */
export function unavailable(job: State): string | null {
  if (job.availability === "closed") return "Closed";
  if (job.availability !== "active") return "No longer active";
  return job.status === "possibly_stale" ? "May be closed" : null;
}
