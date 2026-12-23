"use client";

import { useSyncExternalStore } from "react";

import { MINIAPP_READY, telegramWebApp, type TelegramWebApp } from "./telegram";

const subscribe = (onChange: () => void) => {
  window.addEventListener(MINIAPP_READY, onChange);
  return () => window.removeEventListener(MINIAPP_READY, onChange);
};

/**
 * The Telegram app once Mini App mode is on, otherwise null. Telegram's script
 * loads after the page, so this can turn on a moment after the first render.
 */
export function useMiniApp(): TelegramWebApp | null {
  return useSyncExternalStore(
    subscribe,
    () => (document.documentElement.dataset.miniapp === "true" ? telegramWebApp() : null),
    () => null,
  );
}
