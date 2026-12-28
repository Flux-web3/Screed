"use client";

import { useEffect } from "react";

import { MINIAPP_FLAG } from "@/lib/telegram";

const TRIED = "screed:miniapp-return";
const ONCE_PER_MS = 60_000;

/**
 * Inside Telegram an ended session is renewed by the Mini App entry, without a website
 * sign-in. At most once a minute: a client that refuses the cookie must not go round in circles.
 */
export function MiniAppReturn({ next }: { next: string }) {
  useEffect(() => {
    if (sessionStorage.getItem(MINIAPP_FLAG) !== "1") return;
    if (Date.now() - Number(sessionStorage.getItem(TRIED) ?? 0) < ONCE_PER_MS) return;
    sessionStorage.setItem(TRIED, String(Date.now()));
    window.location.replace(`/miniapp?next=${encodeURIComponent(next)}`);
  }, [next]);
  return null;
}
