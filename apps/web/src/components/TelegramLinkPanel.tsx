"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import type { TelegramLink, TelegramStatus } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { formatDateTime } from "@/lib/format";
import { telegramWebApp } from "@/lib/telegram";

import { Status } from "./States";

export function TelegramLinkPanel({ status }: { status: TelegramStatus }) {
  const router = useRouter();
  const [link, setLink] = useState<TelegramLink | null>(null);
  const [message, setMessage] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  if (!status.configured) {
    return <p className="notice">Telegram is not available on this server yet.</p>;
  }
  const open = (url: string) => {
    const app = telegramWebApp();
    if (app?.openTelegramLink) app.openTelegramLink(url);
    else window.open(url, "_blank", "noopener,noreferrer");
  };
  return (
    <div className="stack">
      <Status message={message?.text ?? null} tone={message?.tone} />
      {status.linked ? (
        <section className="card">
          <h2>Linked</h2>
          <p>
            Telegram {status.username ? `@${status.username}` : "account"} is linked
            {status.linked_at ? ` since ${formatDateTime(status.linked_at)}` : ""}.
          </p>
          {status.channel_status && status.channel_status !== "active" ? (
            <p className="notice notice--warning">
              Alerts cannot reach you ({status.channel_status_reason ?? status.channel_status}).
              Open the SCREED bot in Telegram and press Start to reconnect.
            </p>
          ) : null}
          <button
            type="button"
            className="button button--danger"
            disabled={busy}
            onClick={() => dialog.current?.showModal()}
          >
            Unlink Telegram
          </button>
        </section>
      ) : (
        <section className="card">
          <h2>Link your Telegram account</h2>
          <ol>
            <li>Create a one-time link below (valid for a few minutes).</li>
            <li>Open it: Telegram starts a chat with the SCREED bot.</li>
            <li>Press Start. Your account is linked; alerts stay off until you enable them.</li>
          </ol>
          {link ? (
            <div className="stack">
              <button type="button" className="button" onClick={() => open(link.deep_link)}>
                Open Telegram to finish linking
              </button>
              <p className="small muted">
                This link expires {formatDateTime(link.expires_at)} and works once.{" "}
                <button type="button" className="linklike" onClick={() => router.refresh()}>
                  I’ve pressed Start — refresh status
                </button>
              </p>
            </div>
          ) : (
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setMessage(null);
                try {
                  setLink(await api<TelegramLink>("me/telegram/link", { method: "POST" }));
                } catch (caught) {
                  setMessage({ text: errorMessage(caught), tone: "error" });
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? "Creating link…" : "Create linking link"}
            </button>
          )}
        </section>
      )}
      <dialog ref={dialog} aria-labelledby="unlink-title">
        <h2 id="unlink-title">Unlink Telegram?</h2>
        <p>
          Queued alerts are cancelled and you will not receive alerts until you link again. Your
          account, preferences and saved jobs are kept.
        </p>
        <div className="row">
          <button
            type="button"
            className="button button--danger"
            onClick={async () => {
              dialog.current?.close();
              setBusy(true);
              try {
                await api("me/telegram", { method: "DELETE" });
                setMessage({ text: "Telegram unlinked.", tone: "success" });
                router.refresh();
              } catch (caught) {
                setMessage({ text: errorMessage(caught), tone: "error" });
              } finally {
                setBusy(false);
              }
            }}
          >
            Unlink
          </button>
          <button
            type="button"
            className="button button--secondary"
            onClick={() => dialog.current?.close()}
          >
            Cancel
          </button>
        </div>
      </dialog>
    </div>
  );
}
