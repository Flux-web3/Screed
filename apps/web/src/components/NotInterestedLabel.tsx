"use client";

import { useSyncExternalStore } from "react";

import { notInterestedHere, onNotInterestedChange } from "@/lib/viewed";

/** Whether the label is on: what this tab did last, or else what the server says. */
export function useNotInterested(jobId: string, marked: boolean): boolean {
  const here = useSyncExternalStore(
    onNotInterestedChange,
    () => notInterestedHere(jobId),
    () => undefined,
  );
  return here ?? marked;
}

/** "Not interested" on the card of a job the user gets no more alerts about. */
export function NotInterestedLabel({ jobId, marked }: { jobId: string; marked: boolean }) {
  return useNotInterested(jobId, marked) ? (
    <span className="badge badge--mark">Not interested</span>
  ) : null;
}
