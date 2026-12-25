"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import type { HiddenJobOut } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { formatDate } from "@/lib/format";
import { haptic } from "@/lib/telegram";

/** Hidden jobs, each with "Show again", and one button for all of them. */
export function HiddenJobsList({ items, total }: { items: HiddenJobOut[]; total: number }) {
  const router = useRouter();
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const status = useRef<HTMLParagraphElement>(null);

  async function show(key: string, path: string, done: string, ids: string[]) {
    setBusy(key);
    setMessage(null);
    try {
      await api(path, { method: "DELETE" });
      setGone((before) => new Set([...before, ...ids]));
      setMessage({ text: done });
      haptic("success");
      status.current?.focus();
      router.refresh();
    } catch (caught) {
      setMessage({ text: errorMessage(caught), error: true });
    } finally {
      setBusy(null);
    }
  }

  const visible = items.filter((item) => !gone.has(item.job_id));
  return (
    <div className="stack">
      <p
        ref={status}
        tabIndex={-1}
        role="status"
        className={message?.error ? "error-text" : "muted"}
      >
        {message?.text}
      </p>
      {visible.length ? (
        <>
          <ul className="rows">
            {visible.map((item) => (
              <li key={item.job_id} className="item">
                <div className="item__main">
                  {item.available ? (
                    <Link className="item__title" href={`/jobs/${item.job_id}`}>
                      {item.title}
                    </Link>
                  ) : (
                    <span className="item__title">{item.title}</span>
                  )}
                  <span className="small muted">
                    {[
                      item.company_name,
                      item.location_text,
                      `hidden ${formatDate(item.hidden_at)}`,
                      item.available ? null : "no longer listed",
                    ]
                      .filter(Boolean)
                      .join(", ")}
                  </span>
                </div>
                <button
                  type="button"
                  className="button button--small button--secondary"
                  disabled={busy !== null}
                  onClick={() =>
                    show(
                      item.job_id,
                      `me/hidden-jobs/${item.job_id}`,
                      `“${item.title}” can appear in your lists again.`,
                      [item.job_id],
                    )
                  }
                >
                  Show again<span className="visually-hidden"> {item.title}</span>
                </button>
              </li>
            ))}
          </ul>
          <div>
            <button
              type="button"
              className="button button--secondary"
              disabled={busy !== null}
              onClick={() => {
                if (!window.confirm(`Show all ${total} hidden jobs again?`)) return;
                void show(
                  "all",
                  "me/hidden-jobs",
                  "All your hidden jobs can appear in your lists again.",
                  items.map((item) => item.job_id),
                );
              }}
            >
              Show all again
            </button>
          </div>
        </>
      ) : null}
    </div>
  );
}
