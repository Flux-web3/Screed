"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { ProfileOut } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";

/** Headline, summary and links: fields of the existing profile. */
export function ProfileIntroForm({ profile }: { profile: ProfileOut }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const text = (name: string) => String(data.get(name) ?? "").trim() || null;
    const urls = String(data.get("profile_urls") ?? "")
      .split("\n")
      .map((u) => u.trim())
      .filter(Boolean);
    setBusy(true);
    setMessage(null);
    try {
      await api("me/profile", {
        method: "PATCH",
        body: { headline: text("headline"), summary: text("summary"), profile_urls: urls },
      });
      setMessage({ ok: true, text: "Saved." });
      router.refresh();
    } catch (caught) {
      setMessage({ ok: false, text: errorMessage(caught) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={(e) => void submit(e)} aria-label="Headline and summary">
      <div className="field">
        <label htmlFor="p-headline">Headline</label>
        <input
          id="p-headline"
          name="headline"
          maxLength={160}
          defaultValue={profile.headline ?? ""}
        />
      </div>
      <div className="field">
        <label htmlFor="p-summary">Summary</label>
        <textarea
          id="p-summary"
          name="summary"
          rows={4}
          maxLength={4000}
          defaultValue={profile.summary ?? ""}
        />
      </div>
      <div className="field">
        <label htmlFor="p-urls">Links (portfolio, GitHub…), one per line, up to 5</label>
        <textarea
          id="p-urls"
          name="profile_urls"
          rows={2}
          defaultValue={profile.profile_urls.join("\n")}
        />
      </div>
      {message ? (
        <p
          className={message.ok ? "notice notice--success" : "notice notice--error"}
          role={message.ok ? "status" : "alert"}
        >
          {message.text}
        </p>
      ) : null}
      <div className="row">
        <button className="button" type="submit" disabled={busy}>
          {busy ? "Saving…" : "Save"}
        </button>
      </div>
    </form>
  );
}
