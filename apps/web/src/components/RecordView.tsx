"use client";

import { useEffect } from "react";

import { api } from "@/lib/client";
import { markOpened } from "@/lib/viewed";

/**
 * Says that this job is on the screen, so it moves from the lists to "Viewed jobs". The
 * browser does it, not the server: a page loaded ahead of time has not been opened.
 */
export function RecordView({ jobId }: { jobId: string }) {
  useEffect(() => {
    api(`me/viewed-jobs/${jobId}`, { method: "PUT", keepalive: true })
      .then(() => markOpened(jobId))
      .catch(() => {}); // It then stays in the lists.
  }, [jobId]);
  return null;
}
