"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { api, errorMessage } from "@/lib/client";
import { formatDate } from "@/lib/format";
import { haptic } from "@/lib/telegram";
import { markAllUnviewed, markViewed } from "@/lib/viewed";

export type PutAside = {
  job_id: string;
  title: string;
  company_name: string | null;
  location_text: string | null;
  available: boolean;
  /** When it was hidden or last opened. */
  at: string;
};

const WORDS = {
  hidden: {
    path: "me/hidden-jobs",
    one: "Show again",
    all: "Show all again",
    ask: (total: number) => `Show all ${total} hidden jobs again?`,
    done: (title: string) => `“${title}” can appear in your lists again.`,
    allDone: "All your hidden jobs can appear in your lists again.",
  },
  viewed: {
    path: "me/viewed-jobs",
    one: "Mark as unviewed",
    all: "Mark all as unviewed",
    ask: (total: number) => `Mark all ${total} viewed jobs as unviewed?`,
    done: (title: string) => `“${title}” is marked as unviewed.`,
    allDone: "All your viewed jobs are marked as unviewed.",
  },
};

/** The jobs a user hid, or the jobs they opened, each with a button to undo it, and one for all. */
export function PutAsideList({
  kind,
  items,
  total,
}: {
  kind: keyof typeof WORDS;
  items: PutAside[];
  total: number;
}) {
  const words = WORDS[kind];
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
      if (kind === "viewed") {
        if (key === "all") markAllUnviewed(ids);
        else markViewed(key, false);
      }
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
                      `${kind} ${formatDate(item.at)}`,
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
                    show(item.job_id, `${words.path}/${item.job_id}`, words.done(item.title), [
                      item.job_id,
                    ])
                  }
                >
                  {words.one}
                  <span className="visually-hidden"> {item.title}</span>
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
                if (!window.confirm(words.ask(total))) return;
                void show(
                  "all",
                  words.path,
                  words.allDone,
                  items.map((item) => item.job_id),
                );
              }}
            >
              {words.all}
            </button>
          </div>
        </>
      ) : null}
    </div>
  );
}
