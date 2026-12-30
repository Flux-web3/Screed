"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, errorMessage } from "@/lib/client";
import { haptic } from "@/lib/telegram";
import { markNotInterested } from "@/lib/viewed";

import { useNotInterested } from "./NotInterestedLabel";

/**
 * Says "do not recommend this job", and takes it back. The job stays in the search and the
 * matches; hiding it is another button.
 */
export function NotInterestedButton({
  jobId,
  title,
  marked,
  className,
}: {
  jobId: string;
  /** Read out with the button, where several jobs are on the page. */
  title?: string;
  marked: boolean;
  className: string;
}) {
  const router = useRouter();
  const on = useNotInterested(jobId, marked);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);

  async function toggle() {
    if (busy) return;
    setBusy(true);
    setMessage(null);
    try {
      await api(`me/not-interested-jobs/${jobId}`, { method: on ? "DELETE" : "PUT" });
      markNotInterested(jobId, !on);
      setMessage({
        text: on
          ? "“Not interested” removed. SCREED can recommend this job again."
          : "Marked “Not interested”. SCREED no longer recommends this job. It stays in your search and matches.",
      });
      haptic("select");
      router.refresh(); // Copies of the job have the label too.
    } catch (caught) {
      setMessage({ text: errorMessage(caught), error: true });
      haptic("error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {/* Not `disabled` while it works: that would take the keyboard focus away. */}
      <button type="button" className={className} aria-busy={busy} onClick={toggle}>
        <span>
          {on ? "Remove “Not interested”" : "Not interested"}
          {title ? (
            <span className="visually-hidden">
              {on ? " from " : " in "}
              {title}
            </span>
          ) : null}
        </span>
      </button>
      <span role="status" className={message?.error ? "error-text" : "visually-hidden"}>
        {message?.text}
      </span>
    </>
  );
}
