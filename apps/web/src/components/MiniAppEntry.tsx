"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { BrandMark } from "@/components/Brand";
import { ApiError } from "@/lib/api/errors";
import { authAction } from "@/lib/client";
import { safeNext } from "@/lib/navigation";
import { MINIAPP_FLAG, routeForStartParam, telegramWebApp } from "@/lib/telegram";

type State =
  | { kind: "detecting" }
  | { kind: "browser" }
  | { kind: "signing_in" }
  | { kind: "not_linked" }
  | { kind: "invalid" }
  | { kind: "disabled" }
  | { kind: "unavailable" }
  | { kind: "error"; message: string; offline: boolean };

const WAIT_FOR_SCRIPT_MS = 3000;

/**
 * Mini App entry: sends Telegram's raw signed initData to the server, which
 * verifies it and signs in an already-linked account. Outside Telegram this
 * page explains how to open SCREED as a Mini App and links to the website.
 */
export function MiniAppEntry() {
  const [state, setState] = useState<State>({ kind: "detecting" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const begin = async () => {
      const app = telegramWebApp();
      if (!app) {
        if (!cancelled) setState({ kind: "browser" });
        return;
      }
      sessionStorage.setItem(MINIAPP_FLAG, "1");
      setState({ kind: "signing_in" });
      try {
        await authAction("telegram", { init_data: app.initData });
        if (cancelled) return;
        // The start parameter only chooses a page; it grants nothing. Bot buttons
        // that open the Mini App directly pass it as ?start= instead.
        // `next` is the page on which a session ended (MiniAppReturn).
        const query = new URLSearchParams(window.location.search);
        const start = app.initDataUnsafe?.start_param ?? query.get("start");
        window.location.replace(safeNext(query.get("next"), routeForStartParam(start)));
      } catch (caught) {
        if (cancelled) return;
        const code = caught instanceof ApiError ? caught.code : "";
        if (code === "telegram_not_linked") setState({ kind: "not_linked" });
        else if (code === "invalid_init_data") setState({ kind: "invalid" });
        else if (code === "account_disabled") setState({ kind: "disabled" });
        else if (code === "telegram_not_configured") setState({ kind: "unavailable" });
        else
          setState({
            kind: "error",
            message: caught instanceof ApiError ? caught.message : "Sign-in failed.",
            offline: code === "network_error",
          });
      }
    };
    if (window.Telegram?.WebApp) {
      void begin();
      return () => {
        cancelled = true;
      };
    }
    // TelegramBridge injects the Telegram script on /miniapp; wait briefly for it.
    const started = Date.now();
    const timer = window.setInterval(() => {
      if (window.Telegram?.WebApp || Date.now() - started > WAIT_FOR_SCRIPT_MS) {
        window.clearInterval(timer);
        void begin();
      }
    }, 100);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [attempt]);

  // Sign-in failed because the connection dropped: try again when it returns.
  const waiting = state.kind === "error" && state.offline;
  useEffect(() => {
    if (!waiting) return;
    const again = () => setAttempt((n) => n + 1);
    window.addEventListener("online", again);
    return () => window.removeEventListener("online", again);
  }, [waiting]);

  const retry = (
    <button type="button" className="button" onClick={() => setAttempt((n) => n + 1)}>
      Try again
    </button>
  );

  return (
    <section
      className="miniapp-entry"
      aria-live="polite"
      aria-busy={state.kind === "detecting" || state.kind === "signing_in"}
    >
      <BrandMark className="miniapp-entry__mark" />
      <h1>SCREED in Telegram</h1>
      {state.kind === "detecting" || state.kind === "signing_in" ? (
        <p role="status" className="tg-login__waiting muted">
          <span className="spinner" aria-hidden="true" />
          {state.kind === "detecting" ? "Starting…" : "Signing you in with Telegram…"}
        </p>
      ) : null}
      {state.kind === "browser" ? (
        <>
          <p>
            This page is the SCREED Telegram Mini App. Open it from the SCREED bot in Telegram to
            sign in automatically.
          </p>
          <p>
            You can use everything on the website too: <Link href="/jobs">find jobs</Link> or{" "}
            <Link href="/login">sign in</Link>.
          </p>
          <noscript>
            <p>JavaScript is required for the Mini App.</p>
          </noscript>
        </>
      ) : null}
      {state.kind === "not_linked" ? (
        <p className="notice notice--error" role="alert">
          SCREED could not set up your account from Telegram. Close and reopen the Mini App from the
          bot.
        </p>
      ) : null}
      {state.kind === "invalid" ? (
        <>
          <p className="notice notice--error" role="alert">
            Telegram sign-in data was invalid or has expired. Close and reopen the Mini App from the
            bot.
          </p>
          {retry}
        </>
      ) : null}
      {state.kind === "disabled" ? (
        <p className="notice notice--error" role="alert">
          This SCREED account is disabled.
        </p>
      ) : null}
      {state.kind === "unavailable" ? (
        <p className="notice">Telegram sign-in is not available on this server yet.</p>
      ) : null}
      {state.kind === "error" ? (
        <>
          <p className="notice notice--error" role="alert">
            {state.message}
          </p>
          {retry}
        </>
      ) : null}
    </section>
  );
}
