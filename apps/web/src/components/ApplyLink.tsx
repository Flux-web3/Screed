"use client";

import { NativeAction } from "@/components/NativeAction";
import { api } from "@/lib/client";

/**
 * The way out to the employer's or source's own page. For a signed-in user SCREED
 * remembers that the link was opened (never that they applied). The link does not wait
 * for that, and works the same if it fails.
 */
export function ApplyLink({
  jobId,
  url,
  signedIn,
}: {
  jobId: string;
  url: string;
  signedIn: boolean;
}) {
  const remember = () => {
    if (!signedIn) return;
    api(`me/application-links/${jobId}`, { method: "PUT", keepalive: true }).catch(() => {});
  };
  return (
    <>
      <a
        id="job-apply"
        className="button"
        href={url}
        target="_blank"
        rel="noopener noreferrer nofollow"
        onClick={remember}
        // A middle click opens the link too, without a click event.
        onAuxClick={(event) => (event.button === 1 ? remember() : undefined)}
      >
        <span>
          Apply<span className="job-bar__long"> on the original posting</span>
          <span className="visually-hidden"> (opens in a new tab)</span>
        </span>
      </a>
      <NativeAction target="job-apply" text="Apply on the original posting" onOpen={remember} />
    </>
  );
}
