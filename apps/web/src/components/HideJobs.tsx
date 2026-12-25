"use client";

import { useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { api, errorMessage } from "@/lib/client";
import { haptic } from "@/lib/telegram";

import { Icon } from "./Icon";

type Job = { id: string; title: string };
type Notice = { job: Job; error?: string };

const HideContext = createContext<{ gone: ReadonlySet<string>; hide: (job: Job) => void }>({
  gone: new Set(),
  hide: () => {},
});

/** How long "Undo" stays. Hovering or focusing it stops the clock. */
const UNDO_MS = 10_000;
/** After a card leaves, the next one moves under the same finger: ignore a double tap. */
const DOUBLE_TAP_MS = 400;

const cards = () => [...document.querySelectorAll<HTMLElement>("[data-hideable]")];
const focusCard = (card: HTMLElement | undefined) =>
  card?.querySelector<HTMLElement>("[data-hide]")?.focus({ preventScroll: true });

/**
 * Wraps a list of jobs the user can clear. A card leaves at once, the server is told, and
 * the page is read again so the next job takes the free place. It must stay mounted when
 * the list becomes empty, or "Undo" would go with the last card.
 */
export function HideJobs({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const [notice, setNotice] = useState<Notice | null>(null);
  const [held, setHeld] = useState(false);
  const last = useRef(0);
  /** The job that gets the focus once it is back on the page. */
  const wanted = useRef<string | null>(null);
  // One request at a time: "Undo" pressed at once must not overtake the hiding.
  const queue = useRef<Promise<unknown>>(Promise.resolve());

  const mark = (id: string, hidden: boolean) =>
    setGone((before) => {
      const after = new Set(before);
      if (hidden) after.add(id);
      else after.delete(id);
      return after;
    });

  const send = useCallback(
    (job: Job, hidden: boolean) => {
      queue.current = queue.current.then(async () => {
        try {
          await api(`me/hidden-jobs/${job.id}`, { method: hidden ? "PUT" : "DELETE" });
          router.refresh();
        } catch (caught) {
          mark(job.id, !hidden);
          setNotice({ job, error: errorMessage(caught) });
          haptic("error");
        }
      });
    },
    [router],
  );

  const hide = useCallback(
    (job: Job) => {
      const now = Date.now();
      if (now - last.current < DOUBLE_TAP_MS) return;
      last.current = now;
      wanted.current = null;
      const all = cards();
      const index = all.findIndex((card) => card.dataset.hideable === job.id);
      const next = all[index + 1] ?? all[index - 1];
      mark(job.id, true);
      setNotice({ job });
      haptic("select");
      if (next) focusCard(next);
      else requestAnimationFrame(() => document.getElementById("undo-hide")?.focus());
      send(job, true);
    },
    [send],
  );

  const undo = useCallback(() => {
    if (!notice || notice.error) return;
    const { job } = notice;
    last.current = 0; // The next press is meant, however soon it comes.
    mark(job.id, false);
    setNotice(null);
    setHeld(false);
    haptic("select");
    wanted.current = job.id;
    focusCard(cards()[0]);
    send(job, false);
  }, [notice, send]);

  // Runs after every drawing: the card may return only when the page has been read again.
  useEffect(() => {
    const card = cards().find((c) => c.dataset.hideable === wanted.current);
    if (!card) return;
    wanted.current = null;
    focusCard(card);
  });

  useEffect(() => {
    if (!notice || held) return;
    const timer = setTimeout(() => setNotice(null), UNDO_MS);
    return () => clearTimeout(timer);
  }, [notice, held]);

  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "z" || !(event.ctrlKey || event.metaKey) || event.shiftKey)
        return;
      if ((event.target as Element).closest?.("input, textarea, select")) return;
      event.preventDefault();
      undo();
    };
    if (!notice || notice.error) return;
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [notice, undo]);

  return (
    <HideContext.Provider value={{ gone, hide }}>
      {children}
      <div className="undo" aria-live="polite">
        {notice ? (
          <div
            className="undo__box"
            onPointerEnter={() => setHeld(true)}
            onPointerLeave={() => setHeld(false)}
            onFocus={() => setHeld(true)}
            onBlur={() => setHeld(false)}
          >
            {notice.error ? (
              <p className="error-text">
                Nothing was changed for “{notice.job.title}”. {notice.error}
              </p>
            ) : (
              <>
                <p>
                  <span className="visually-hidden">{notice.job.title}: </span>Job hidden
                </p>
                <button
                  id="undo-hide"
                  type="button"
                  className="button button--small button--secondary"
                  aria-keyshortcuts="Control+Z Meta+Z"
                  onClick={undo}
                >
                  Undo
                </button>
              </>
            )}
          </div>
        ) : null}
      </div>
    </HideContext.Provider>
  );
}

/** One entry of a list inside `HideJobs`. */
export function HideableJob({ id, children }: { id: string; children: ReactNode }) {
  const { gone } = useContext(HideContext);
  return gone.has(id) ? null : <li data-hideable={id}>{children}</li>;
}

/** The X on a card: this job, and copies of it, leave this user's lists. */
export function HideJobButton({ jobId, title }: { jobId: string; title: string }) {
  const { hide } = useContext(HideContext);
  return (
    <button
      type="button"
      className="icon-button hide-job"
      title="Not interested"
      data-hide
      onClick={() => hide({ id: jobId, title })}
    >
      <Icon name="close" />
      <span className="visually-hidden">Not interested in {title}</span>
    </button>
  );
}
