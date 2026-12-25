"use client";

import { useEffect } from "react";

import { api } from "@/lib/client";

/** NativeAction sends this to a link it opens through Telegram, where no click happens. */
export const OPENED = "screed:opened";

/**
 * Counts presses on this page's links to the original advert: every link that names its
 * source in `data-advert-source`. The link never waits for the count and works without it.
 */
export function CountApplyClicks({ jobId }: { jobId: string }) {
  useEffect(() => {
    const count = (event: Event) => {
      // The middle button opens a link too; the right one only opens a menu.
      if (event.type === "auxclick" && (event as MouseEvent).button !== 1) return;
      const link = event.target instanceof Element ? event.target.closest("a") : null;
      const source = link?.dataset.advertSource;
      if (!source) return;
      api(`jobs/${jobId}/clicks`, {
        method: "POST",
        body: { source_key: source },
        keepalive: true,
      }).catch(() => {});
    };
    const events = ["click", "auxclick", OPENED];
    events.forEach((name) => document.addEventListener(name, count));
    return () => events.forEach((name) => document.removeEventListener(name, count));
  }, [jobId]);
  return null;
}
