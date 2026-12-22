"use client";

import { useEffect, useRef, useState } from "react";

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
  const timer = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timer.current) window.clearTimeout(timer.current);
    },
    [],
  );

  const poll = async () => {
    try {
      const result = await authAction<{ status: string }>("telegram-login", { action: "poll" });
      if (result.status === "approved") {
        setState({ kind: "done" });
        window.location.assign(next);
        return;
      }
      timer.current = window.setTimeout(() => void poll(), POLL_MS);
    } catch (caught) {
      const expired = caught instanceof ApiError && caught.status === 410;
      setState({
        kind: "error",
        message: expired
          ? "That sign-in expired. Start again."
          : caught instanceof ApiError && caught.status === 403
            ? "Sign-in was declined in Telegram."
            : errorMessage(caught),
      });
    }
  };

  const start = async () => {
    setState({ kind: "starting" });
    try {
      const started = await authAction<Started>("telegram-login", { action: "start" });
      setState({ kind: "waiting", started });
      window.open(started.deep_link, "_blank", "noopener");
      timer.current = window.setTimeout(() => void poll(), POLL_MS);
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
