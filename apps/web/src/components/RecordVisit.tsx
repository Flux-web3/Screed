"use client";

import { useEffect } from "react";

import { api } from "@/lib/client";

/**
 * Says that these matches are on the screen, so they are not called new at the next visit.
 * The browser does it, not the server: a page loaded ahead of time has not been seen.
 * `seenThrough` is left out further down the list, which only keeps the visit going.
 */
export function RecordVisit({
  preferenceId,
  seenThrough,
}: {
  preferenceId: string;
  seenThrough: string | null;
}) {
  useEffect(() => {
    api("me/matches/visit", {
      method: "POST",
      body: { preference_id: preferenceId, seen_through: seenThrough },
      keepalive: true,
    }).catch(() => {}); // The same jobs are then new once more.
  }, [preferenceId, seenThrough]);
  return null;
}
