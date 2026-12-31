"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

/** After this long without an answer the page looks busy; faster pages show nothing. */
const SHOW_AFTER = 200;
/** The error page or the browser has taken over by then. */
const GIVE_UP = 30_000;

/** Whether pressing this link loads another page of SCREED in this tab. */
export function opensPage(event: MouseEvent, here: Location): boolean {
  if (event.defaultPrevented || event.button !== 0) return false;
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return false;
  const link = (event.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
  if (!link || (link.target && link.target !== "_self") || link.hasAttribute("download"))
    return false;
  const to = new URL(link.href, here.href);
  // A link to a place on this page loads nothing.
  return (
    to.origin === here.origin && `${to.pathname}${to.search}` !== `${here.pathname}${here.search}`
  );
}

/**
 * A line at the top while the next page loads: the old page stays in view until the new
 * one is ready, so without it a press seems to do nothing on a slow connection.
 */
export function PageProgress() {
  const address = `${usePathname()}?${useSearchParams()}`;
  // Where the user was when they pressed: arriving anywhere else ends it.
  const [from, setFrom] = useState<string | null>(null);
  useEffect(() => {
    let show: ReturnType<typeof setTimeout>;
    let stop: ReturnType<typeof setTimeout>;
    // On the way down, before the router takes the press.
    const onClick = (event: MouseEvent) => {
      if (!opensPage(event, window.location)) return;
      clearTimeout(show);
      clearTimeout(stop);
      show = setTimeout(() => setFrom(address), SHOW_AFTER);
      stop = setTimeout(() => setFrom(null), GIVE_UP);
    };
    document.addEventListener("click", onClick, true);
    return () => {
      document.removeEventListener("click", onClick, true);
      clearTimeout(show);
      clearTimeout(stop);
    };
  }, [address]);
  const busy = from === address;
  return (
    // Not role="status": that belongs to what the page itself has to say.
    <div aria-live="polite" className="page-progress" data-busy={busy}>
      {busy ? <span className="visually-hidden">Loading the page…</span> : null}
    </div>
  );
}
