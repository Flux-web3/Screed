"use client";

import { useRef, useState } from "react";

import { telegramWebApp } from "@/lib/telegram";

import { Icon } from "./Icon";

/**
 * Shares a job with a link that opens it in SCREED on Telegram. The link holds the job and
 * nothing about who shares it.
 */
export function ShareJobButton({ url, text }: { url: string; text: string }) {
  const [message, setMessage] = useState<string | null>(null);
  const link = useRef<HTMLInputElement>(null);
  const [showLink, setShowLink] = useState(false);

  async function share() {
    setMessage(null);
    const app = telegramWebApp();
    if (app?.openTelegramLink) {
      const query = new URLSearchParams({ url, text }).toString().replaceAll("+", "%20");
      app.openTelegramLink(`https://t.me/share/url?${query}`);
      return;
    }
    if (typeof navigator.share === "function") {
      try {
        await navigator.share({ title: text, text, url });
        return;
      } catch (caught) {
        // Closing the share sheet is not a failure; anything else falls back to the link.
        if (caught instanceof DOMException && caught.name === "AbortError") return;
      }
    }
    try {
      await navigator.clipboard.writeText(url);
      setMessage("Link copied");
    } catch {
      setShowLink(true);
      requestAnimationFrame(() => link.current?.select());
    }
  }

  return (
    <span className="row">
      <button
        type="button"
        className="button button--small button--secondary"
        onClick={() => void share()}
      >
        <Icon name="share" />
        Share
      </button>
      <span role="status" className="small">
        {message}
      </span>
      {showLink ? (
        <input ref={link} readOnly value={url} aria-label="Link to this job" size={24} />
      ) : null}
    </span>
  );
}
