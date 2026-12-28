"use client";

import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api/errors";
import { authAction, errorMessage } from "@/lib/client";

type Started = { deep_link: string; confirm_word: string; expires_at: string };
type State =
  | { kind: "idle" }
  | { kind: "starting" }
  | { kind: "waiting"; started: Started }
  | { kind: "done" }
  | { kind: "error"; message: string };

const POLL_MS = 2000;
/** The pause doubles up to this while the server or the connection fails. */
const MAX_POLL_MS = 15_000;
/** The API keeps an approval for a minute after the request expired. */
const GRACE_MS = 60_000;
const STORED = "screed:tg-login";

/** A phone may drop this page while Telegram is in front. It picks the sign-in up again. */
function stored(): Started | null {
  try {
    const started = JSON.parse(sessionStorage.getItem(STORED) ?? "null") as Started | null;
    return started && Date.parse(started.expires_at) > Date.now() ? started : null;
  } catch {
    return null;
  }
}

/** Only an answer about the request itself ends the wait: refused, expired or not valid. */
function isFinal(caught: unknown): boolean {
  if (!(caught instanceof ApiError)) return false;
  const { status } = caught;
  return status >= 400 && status < 500 && status !== 408 && status !== 429;
}

/**
 * "Continue with Telegram": the website asks the SCREED bot to approve this
 * browser. Telegram is the account; no password or separate website account.
 */
export function TelegramLogin({
  next,
  label = "Continue with Telegram",
}: {
  next: string;
  label?: string;
}) {
  const [state, setState] = useState<State>({ kind: "idle" });
  const waitingFor = state.kind === "waiting" ? state.started : null;

  useEffect(() => {
    // After the first render, which must equal the server's.
    const again = window.setTimeout(() => {
      const started = stored();
      if (started) setState({ kind: "waiting", started });
    });
    return () => window.clearTimeout(again);
  }, []);

  // Asks until the user has answered in Telegram. A lost connection, a server error or
  // "too many requests" says nothing about that answer, so it only waits longer.
  useEffect(() => {
    if (!waitingFor) return;
    let stopped = false;
    let asking = false;
    let failures = 0;
    let timer = 0;
    const finish = (result: State) => {
      stopped = true;
      sessionStorage.removeItem(STORED);
      setState(result);
    };
    const later = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => void poll(), Math.min(POLL_MS * 2 ** failures, MAX_POLL_MS));
    };
    const poll = async () => {
      if (stopped || asking) return;
      asking = true;
      try {
        const result = await authAction<{ status: string }>("telegram-login", { action: "poll" });
        if (stopped) return;
        failures = 0;
        if (result.status === "approved") {
          finish({ kind: "done" });
          window.location.assign(next);
          return;
        }
      } catch (caught) {
        if (stopped) return;
        failures += 1;
        const expired = caught instanceof ApiError && caught.status === 410;
        const declined = caught instanceof ApiError && caught.status === 403;
        const over = Date.parse(waitingFor.expires_at) + GRACE_MS <= Date.now();
        if (isFinal(caught) || over) {
          finish({
            kind: "error",
            message:
              expired || (over && !isFinal(caught))
                ? "That sign-in expired. Start again."
                : declined
                  ? "Sign-in was declined in Telegram."
                  : errorMessage(caught),
          });
          return;
        }
      } finally {
        asking = false;
      }
      later();
    };
    // Back from Telegram, or online again: ask at once.
    const now = () => {
      if (document.visibilityState === "visible") void poll();
    };
    later();
    document.addEventListener("visibilitychange", now);
    window.addEventListener("online", now);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", now);
      window.removeEventListener("online", now);
    };
  }, [waitingFor, next]);

  const start = async () => {
    setState({ kind: "starting" });
    try {
      const started = await authAction<Started>("telegram-login", { action: "start" });
      sessionStorage.setItem(STORED, JSON.stringify(started));
      setState({ kind: "waiting", started });
      window.open(started.deep_link, "_blank", "noopener");
    } catch (caught) {
      setState({ kind: "error", message: errorMessage(caught) });
    }
  };

  if (state.kind === "waiting") {
    return (
      <div className="tg-login" role="status" aria-live="polite">
        <p className="tg-login__step">Approve this sign-in in Telegram</p>
        <p
          className="tg-login__word"
          aria-label={`Confirmation word ${state.started.confirm_word}`}
        >
          {state.started.confirm_word}
        </p>
        <p className="muted">
          The bot will show this word. Tap <b>Approve</b> only if it matches.
        </p>
        <a
          className="button button--telegram"
          href={state.started.deep_link}
          target="_blank"
          rel="noopener"
        >
          Open Telegram
        </a>
        <button
          type="button"
          className="linklike"
          onClick={() => {
            sessionStorage.removeItem(STORED);
            setState({ kind: "idle" });
          }}
        >
          Start again
        </button>
        <p className="muted tg-login__waiting">
          <span className="spinner" aria-hidden="true" /> Waiting for approval…
        </p>
      </div>
    );
  }
  return (
    <div className="tg-login">
      <button
        type="button"
        className="button button--telegram button--block"
        onClick={() => void start()}
        disabled={state.kind === "starting" || state.kind === "done"}
      >
        <TelegramIcon />
        {state.kind === "starting"
          ? "Opening Telegram…"
          : state.kind === "done"
            ? "Signed in"
            : label}
      </button>
      {state.kind === "error" ? (
        <p className="notice notice--error" role="alert">
          {state.message}
        </p>
      ) : null}
    </div>
  );
}

function TelegramIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path
        fill="currentColor"
        d="M21.9 4.3 18.7 19.4c-.2 1.1-.9 1.3-1.8.8l-4.9-3.6-2.4 2.3c-.3.3-.5.5-1 .5l.3-5 9.2-8.3c.4-.4-.1-.6-.6-.2L6.1 13 1.2 11.5c-1.1-.3-1.1-1.1.2-1.6L20.6 2.6c.9-.3 1.7.2 1.3 1.7Z"
      />
    </svg>
  );
}
