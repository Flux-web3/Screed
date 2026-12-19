"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { MINIAPP_FLAG, TELEGRAM_SCRIPT, applyTheme, telegramWebApp } from "@/lib/telegram";

/**
 * Activates Mini App behaviour only when SCREED is opened from Telegram (the
 * /miniapp entry sets a session flag). On the normal website it does nothing
 * and loads no Telegram code.
 */
export function TelegramBridge() {
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    const flagged = pathname.startsWith("/miniapp") || sessionStorage.getItem(MINIAPP_FLAG) === "1";
    if (!flagged) return;
    let cancelled = false;
    const start = () => {
      const app = telegramWebApp();
      if (!app || cancelled) return;
      sessionStorage.setItem(MINIAPP_FLAG, "1");
      const root = document.documentElement;
      root.dataset.miniapp = "true";
      applyTheme(app, root);
      app.ready();
      app.expand?.();
      const onTheme = () => applyTheme(app, root);
      app.onEvent?.("themeChanged", onTheme);
    };
    if (window.Telegram?.WebApp) {
      start();
    } else if (!document.querySelector(`script[src="${TELEGRAM_SCRIPT}"]`)) {
      const script = document.createElement("script");
      script.src = TELEGRAM_SCRIPT;
      script.async = true;
      script.onload = start;
      document.head.appendChild(script);
    }
    return () => {
      cancelled = true;
    };
  }, [pathname]);

  // Telegram's BackButton mirrors browser history inside the Mini App.
  useEffect(() => {
    const app = telegramWebApp();
    if (!app?.BackButton || document.documentElement.dataset.miniapp !== "true") return;
    const back = () => router.back();
    if (pathname === "/miniapp" || pathname === "/dashboard") app.BackButton.hide();
    else app.BackButton.show();
    app.BackButton.onClick(back);
    return () => app.BackButton?.offClick(back);
  }, [pathname, router]);

  return null;
}
