"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { api, errorMessage } from "@/lib/client";
import { haptic } from "@/lib/telegram";
import { noOpenedJobs, onOpenedChange, openedJobs } from "@/lib/viewed";

import { Icon } from "./Icon";
import { SwipeCard } from "./SwipeCard";

type Job = { id: string; title: string };
type Notice = { job: Job; error?: string; tip?: boolean; moved?: boolean };

const HideContext = createContext<{
  gone: ReadonlySet<string>;
  hide: (job: Job, swiped?: boolean) => boolean;
  leftBehind: (job: Job) => void;
}>({
  gone: new Set(),
  hide: () => false,
  leftBehind: () => {},
});

/** How long "Undo" stays. Hovering or focusing it stops the clock. */
const UNDO_MS = 10_000;
/** After a card leaves, the next one moves under the same finger: ignore a double tap. */
const DOUBLE_TAP_MS = 400;

/** Said once: afterwards the user knows where an opened job goes. */
let toldAboutViewed = false;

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
    (job: Job, swiped = false) => {
      const now = Date.now();
      if (now - last.current < DOUBLE_TAP_MS) return false;
      last.current = now;
      wanted.current = null;
      const all = cards();
      const index = all.findIndex((card) => card.dataset.hideable === job.id);
      const next = all[index + 1] ?? all[index - 1];
      mark(job.id, true);
      // Nothing on the screen shows that a card can be swiped, so the X says it.
      setNotice({ job, tip: !swiped && matchMedia("(pointer: coarse)").matches });
      haptic("select");
      if (next) focusCard(next);
      else requestAnimationFrame(() => document.getElementById("undo-hide")?.focus());
      send(job, true);
      return true;
    },
    [send],
  );

  const undo = useCallback(() => {
    if (!notice || notice.error || notice.moved) return;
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

  /** Back on a list that still holds a job opened from it: fill the place it leaves. */
  const leftBehind = useCallback(
    (job: Job) => {
      router.refresh();
      if (toldAboutViewed) return;
      toldAboutViewed = true;
      setNotice({ job, moved: true });
    },
    [router],
  );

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
    if (!notice || notice.error || notice.moved) return;
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [notice, undo]);

  return (
    <HideContext.Provider value={{ gone, hide, leftBehind }}>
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
            ) : notice.moved ? (
              <>
                <p>Jobs you open move to Viewed jobs</p>
                <Link className="button button--small button--secondary" href="/viewed">
                  See them
                </Link>
              </>
            ) : (
              <>
                <p>
                  <span className="visually-hidden">{notice.job.title}: </span>Job hidden
                  {notice.tip ? (
                    <span className="undo__tip">Swipe left to hide, right to open.</span>
                  ) : null}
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

/** One entry of a list inside `HideJobs`. On a touch screen it can be swiped as well. */
export function HideableJob({ job, children }: { job: Job; children: ReactNode }) {
  const { gone, hide, leftBehind } = useContext(HideContext);
  const opened = useSyncExternalStore(onOpenedChange, openedJobs, noOpenedJobs).has(job.id);
  const item = useRef<HTMLLIElement>(null);
  const { id, title } = job;
  useEffect(() => {
    if (opened) leftBehind({ id, title });
  }, [opened, leftBehind, id, title]);
  if (opened || gone.has(id)) return null;
  return (
    <li ref={item} data-hideable={job.id}>
      <SwipeCard
        canClear={() => Boolean(item.current?.querySelector("[data-hide]"))}
        onLeft={() => hide({ id: job.id, title: job.title }, true)}
        onRight={() => item.current?.querySelector<HTMLElement>(".job-card__title a")?.click()}
      >
        {children}
      </SwipeCard>
    </li>
  );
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
