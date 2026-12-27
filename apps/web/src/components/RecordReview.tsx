"use client";

import { useEffect } from "react";

import { api } from "@/lib/client";

/**
 * Says that the user is looking at their applications, so no reminder to review them is sent
 * today. The browser does it, not the server: a page loaded ahead of time has not been seen.
 */
export function RecordReview() {
  useEffect(() => {
    api("me/applications/reviewed", { method: "POST", keepalive: true }).catch(() => {});
  }, []);
  return null;
}
