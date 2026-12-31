"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { api, errorMessage } from "@/lib/client";
import { formatDate } from "@/lib/format";
import { haptic } from "@/lib/telegram";
import {
  markAllUnviewed,
  markNoneNotInterested,
  markNotInterested,
  markViewed,
} from "@/lib/viewed";

export type PutAside = {
  job_id: string;
  title: string;
  company_name: string | null;
  location_text: string | null;
  available: boolean;
  /** When it was marked, or last opened. */
  at: string;
  viewed: boolean;
  hidden: boolean;
  not_interested: boolean;
};

/** The marks are independent: each page says which others a job has. */
const LABELS = { viewed: "Viewed", not_interested: "Not interested", hidden: "Hidden" };
const MARKS = Object.keys(LABELS) as (keyof typeof LABELS)[];

const WORDS = {
  hidden: {
    when: "hidden",
    path: "me/hidden-jobs",
    one: "Show again",
    all: "Show all again",
    ask: (total: number) => `Show all ${total} hidden jobs again?`,
    done: (title: string) => `“${title}” can appear in your lists again.`,
    allDone: "All your hidden jobs can appear in your lists again.",
  },
  viewed: {
    when: "viewed",
    path: "me/viewed-jobs",
    one: "Mark as unviewed",
    all: "Mark all as unviewed",
    ask: (total: number) => `Mark all ${total} viewed jobs as unviewed?`,
    done: (title: string) => `“${title}” is marked as unviewed.`,
    allDone: "All your viewed jobs are marked as unviewed.",
  },
  not_interested: {
    when: "marked",
    path: "me/not-interested-jobs",
    one: "Remove “Not interested”",
    all: "Remove all",
    ask: (total: number) => `Remove “Not interested” from all ${total} jobs?`,
    done: (title: string) => `“${title}” can be recommended to you again.`,
    allDone: "All these jobs can be recommended to you again.",
  },
};

/** The jobs a user hid, opened or is not interested in, each with a button to undo it, and one for all. */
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
      if (kind === "not_interested") {
        if (key === "all") markNoneNotInterested(ids);
        else markNotInterested(key, false);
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
                      `${words.when} ${formatDate(item.at)}`,
                      item.available ? null : "no longer listed",
                    ]
                      .filter(Boolean)
                      .join(", ")}
                  </span>
                  {MARKS.some((mark) => mark !== kind && item[mark]) ? (
                    <span className="row">
                      {MARKS.filter((mark) => mark !== kind && item[mark]).map((mark) => (
                        <span key={mark} className="badge badge--mark">
                          {LABELS[mark]}
                        </span>
                      ))}
                    </span>
                  ) : null}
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
