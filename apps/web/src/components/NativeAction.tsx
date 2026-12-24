"use client";

import { useEffect, useRef } from "react";

import { useMiniApp } from "@/lib/use-miniapp";

/**
 * Hands a page's one main action to Telegram's own bottom button inside the Mini
 * App. The control on the page stays the source of truth: the native button
 * follows its link or clicks it. Without a native button nothing changes. `onOpen`
 * runs when it opens another site itself, because the link is then not clicked.
 */
export function NativeAction({
  target,
  text,
  onOpen,
}: {
  target: string;
  text: string;
  onOpen?: () => void;
}) {
  const app = useMiniApp();
  const opened = useRef(onOpen);
  useEffect(() => {
    opened.current = onOpen;
  });
  useEffect(() => {
    const button = app?.MainButton;
    const control = document.getElementById(target);
    if (!app || !button?.setParams || !control) return;
    const root = document.documentElement;
    const press = () => {
      const url = control instanceof HTMLAnchorElement ? control.href : null;
      // Another site opens in Telegram's browser, so the Mini App stays open behind it.
      if (url && new URL(url).origin !== window.location.origin && app.openLink) {
        opened.current?.();
        app.openLink(url);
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
