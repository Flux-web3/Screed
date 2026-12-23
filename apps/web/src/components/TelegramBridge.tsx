"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { TAB_ROOTS, areaFor } from "@/lib/account-nav";
import {
  MINIAPP_FLAG,
  MINIAPP_READY,
  TELEGRAM_SCRIPT,
  applyTheme,
  telegramWebApp,
} from "@/lib/telegram";
import { useMiniApp } from "@/lib/use-miniapp";

/**
 * Activates Mini App behaviour only when SCREED is opened from Telegram (the
 * /miniapp entry sets a session flag). On the normal website it does nothing
 * and loads no Telegram code.
 */
export function TelegramBridge() {
  const pathname = usePathname();
  const router = useRouter();
  const app = useMiniApp();

  useEffect(() => {
    if (document.documentElement.dataset.miniapp === "true") return;
    const flagged = pathname.startsWith("/miniapp") || sessionStorage.getItem(MINIAPP_FLAG) === "1";
    if (!flagged) return;
    let cancelled = false;
    const start = () => {
      const webApp = telegramWebApp();
      if (!webApp || cancelled) return;
      sessionStorage.setItem(MINIAPP_FLAG, "1");
      const root = document.documentElement;
      root.dataset.miniapp = "true";
      applyTheme(webApp, root);
      webApp.ready();
      webApp.expand?.();
      webApp.onEvent?.("themeChanged", () => applyTheme(webApp, root));
      window.dispatchEvent(new Event(MINIAPP_READY));
    };
    if (window.Telegram?.WebApp) {
      start();
    } else {
      let script = document.querySelector<HTMLScriptElement>(`script[src="${TELEGRAM_SCRIPT}"]`);
      if (!script) {
        script = document.createElement("script");
        script.src = TELEGRAM_SCRIPT;
        script.async = true;
        document.head.appendChild(script);
      }
      script.addEventListener("load", start);
    }
    return () => {
      cancelled = true;
    };
  }, [pathname]);

  // Telegram's Back button: hidden on the pages the tab bar opens, otherwise one
  // step back. A page opened straight from a bot message has nothing behind it,
  // so there it goes up to the page's own area.
  useEffect(() => {
    const button = app?.BackButton;
    if (!button) return;
    if (pathname === "/miniapp" || TAB_ROOTS.includes(pathname)) {
      button.hide();
      return;
    }
    const back = () => {
      if (window.history.length > 1) router.back();
      else router.push(areaFor(pathname)?.href ?? "/dashboard");
    };
    button.show();
    button.onClick(back);
    return () => button.offClick(back);
  }, [app, pathname, router]);

  // Telegram's own menu gets a Settings entry.
  useEffect(() => {
    const button = app?.SettingsButton;
    if (!button) return;
    const open = () => router.push("/account");
    button.show();
    button.onClick(open);
    return () => button.offClick(open);
  }, [app, router]);

  return null;
}
