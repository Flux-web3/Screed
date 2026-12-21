"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { ProfileOut } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { AVAILABILITY } from "@/lib/profile";

/** Voluntary availability and work-eligibility details. */
export function AvailabilityForm({ profile }: { profile: ProfileOut }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const countries = String(data.get("countries") ?? "")
      .split(/[\s,]+/)
      .map((c) => c.trim().toUpperCase())
      .filter(Boolean);
    setBusy(true);
    setMessage(null);
    try {
      await api("me/profile", {
        method: "PATCH",
        body: {
          availability: String(data.get("availability") ?? "") || null,
          available_from: String(data.get("available_from") ?? "") || null,
          work_authorization_countries: countries,
        },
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
    <form className="card stack" onSubmit={(e) => void submit(e)} aria-label="Availability">
      <h2 style={{ fontSize: "1.1rem", margin: 0 }}>Availability</h2>
      <div className="grid-2">
        <div className="field">
          <label htmlFor="a-when">When could you start?</label>
          <select id="a-when" name="availability" defaultValue={profile.availability ?? ""}>
            {AVAILABILITY.map((a) => (
              <option key={a.value} value={a.value}>
                {a.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="a-from">Available from (optional)</label>
          <input
            id="a-from"
            name="available_from"
            type="date"
            defaultValue={profile.available_from ?? ""}
          />
        </div>
      </div>
      <div className="field">
        <label htmlFor="a-auth">Countries where you can work without sponsorship (optional)</label>
        <input
          id="a-auth"
          name="countries"
          placeholder="e.g. GB, IE"
          defaultValue={(profile.work_authorization_countries ?? []).join(", ")}
        />
        <span className="small muted">
          Two-letter country codes. Voluntary; only you can see this.
        </span>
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
          {busy ? "Saving…" : "Save availability"}
        </button>
      </div>
    </form>
  );
}
