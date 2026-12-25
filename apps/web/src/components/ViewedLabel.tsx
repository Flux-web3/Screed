"use client";

import { useSyncExternalStore } from "react";

import { onViewedChange, viewedHere } from "@/lib/viewed";

/** "Viewed" on the card of a job the signed-in user has opened. */
export function ViewedLabel({ jobId, viewed }: { jobId: string; viewed: boolean | null }) {
  const here = useSyncExternalStore(
    onViewedChange,
    () => viewedHere(jobId),
    () => undefined,
  );
  // A visitor (`null`) has no viewed jobs, whatever this tab remembers.
  if (viewed === null || !(here ?? viewed)) return null;
  return <span className="badge badge--viewed">Viewed</span>;
}
