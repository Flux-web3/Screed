"use client";

import { useEffect } from "react";

import { OPENED } from "@/components/CountApplyClicks";
import { useMiniApp } from "@/lib/use-miniapp";

/**
 * Hands a page's one main action to Telegram's own bottom button inside the Mini
 * App. The control on the page stays the source of truth: the native button
 * follows its link or clicks it. Without a native button nothing changes.
 */
export function NativeAction({ target, text }: { target: string; text: string }) {
  const app = useMiniApp();
  useEffect(() => {
    const button = app?.MainButton;
    const control = document.getElementById(target);
    if (!app || !button?.setParams || !control) return;
    const root = document.documentElement;
    const press = () => {
      const url = control instanceof HTMLAnchorElement ? control.href : null;
      // Another site opens in Telegram's browser, so the Mini App stays open behind it.
      if (url && new URL(url).origin !== window.location.origin && app.openLink) {
        app.openLink(url);
        control.dispatchEvent(new Event(OPENED, { bubbles: true }));
      } else control.click();
    };
    button.setParams({ text, is_active: true, is_visible: true });
    button.onClick(press);
    control.dataset.native = "true";
    root.dataset.nativeAction = "true";
    return () => {
      button.offClick(press);
      button.setParams?.({ is_visible: false });
      delete control.dataset.native;
      delete root.dataset.nativeAction;
    };
  }, [app, target, text]);
  return null;
}
