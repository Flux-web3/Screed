"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import type { AccountOut, ProfileOut } from "@/lib/api/types";
import { api, authAction, errorMessage } from "@/lib/client";
import { splitList } from "@/lib/preferences";

import { Status } from "./States";

export function AccountPanel({ account, profile }: { account: AccountOut; profile: ProfileOut }) {
  const router = useRouter();
  const [message, setMessage] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  const run = async (work: () => Promise<unknown>, success: string) => {
    setBusy(true);
    setMessage(null);
    try {
      await work();
      setMessage({ text: success, tone: "success" });
      router.refresh();
    } catch (caught) {
      setMessage({ text: errorMessage(caught), tone: "error" });
    } finally {
      setBusy(false);
    }
  };

  const saveProfile = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const text = (key: string) => String(data.get(key) ?? "").trim() || null;
    const years = text("years_experience");
    const body = {
      display_name: text("display_name"),
      headline: text("headline"),
      country_code: text("country_code")?.toUpperCase() ?? null,
      years_experience: years === null ? null : Number(years),
      skills: splitList(String(data.get("skills") ?? "")),
      preferred_locations: splitList(String(data.get("preferred_locations") ?? "")),
    };
    void run(() => api("me/profile", { method: "PATCH", body }), "Profile saved.");
  };

  const download = async () => {
    setBusy(true);
    setMessage(null);
    try {
      const data = await api<unknown>("me/export");
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "screed-account-export.json";
      anchor.click();
      URL.revokeObjectURL(url);
      setMessage({ text: "Your data export has been downloaded.", tone: "success" });
    } catch (caught) {
      setMessage({ text: errorMessage(caught), tone: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      <Status message={message?.text ?? null} tone={message?.tone} />
      <div className="split">
        <div className="stack">
          <section className="panel" aria-labelledby="email-title">
            <h2 id="email-title">Sign-in</h2>
            <p>
              {account.email ?? "No email"}{" "}
              {account.email_verified ? (
                <span className="badge badge--strong">Verified</span>
              ) : (
                <span className="badge badge--warn">Not verified</span>
              )}
            </p>
            {!account.email_verified && account.email ? (
              <button
                type="button"
                className="button button--secondary button--small tag--fit"
                disabled={busy}
                onClick={() =>
                  run(
                    () => api("auth/email-verification/request", { method: "POST" }),
                    "If your email is not yet verified, a new link has been sent.",
                  )
                }
              >
                Send a new verification email
              </button>
            ) : null}
            <p className="small muted">
              Linked sign-in methods:{" "}
              {account.identities.map((i) => i.provider).join(", ") || "none"}
            </p>
          </section>

          <form className="panel form" onSubmit={saveProfile} aria-labelledby="profile-title">
            <h2 id="profile-title">Your details</h2>
            <div className="grid-2">
              <div className="field">
                <label htmlFor="display_name">Name</label>
                <input
                  id="display_name"
                  name="display_name"
                  type="text"
                  maxLength={80}
                  defaultValue={profile.display_name ?? ""}
                />
              </div>
              <div className="field">
                <label htmlFor="headline">Headline</label>
                <input
                  id="headline"
                  name="headline"
                  type="text"
                  maxLength={160}
                  defaultValue={profile.headline ?? ""}
                />
              </div>
              <div className="field">
                <label htmlFor="country_code">Country code</label>
                <input
                  id="country_code"
                  name="country_code"
                  type="text"
                  maxLength={2}
                  defaultValue={profile.country_code ?? ""}
                />
              </div>
              <div className="field">
                <label htmlFor="years_experience">Years of experience</label>
                <input
                  id="years_experience"
                  name="years_experience"
                  type="number"
                  min={0}
                  max={70}
                  defaultValue={profile.years_experience ?? ""}
                />
              </div>
              <div className="field">
                <label htmlFor="skills">Skills</label>
                <input
                  id="skills"
                  name="skills"
                  type="text"
                  defaultValue={profile.skills.join(", ")}
                />
              </div>
              <div className="field">
                <label htmlFor="preferred_locations">Preferred locations</label>
                <input
                  id="preferred_locations"
                  name="preferred_locations"
                  type="text"
                  defaultValue={profile.preferred_locations.join(", ")}
                />
              </div>
            </div>
            <button type="submit" className="button tag--fit" disabled={busy}>
              Save profile
            </button>
          </form>
        </div>
        <div className="stack">
          <section className="panel" aria-labelledby="data-title">
            <h2 id="data-title">Your data</h2>
            <p>Download everything SCREED stores about your account as JSON.</p>
            <button
              type="button"
              className="button button--secondary"
              disabled={busy}
              onClick={download}
            >
              Export my data
            </button>
          </section>

          <section className="panel" aria-labelledby="delete-account-title">
            <h2 id="delete-account-title">Delete account</h2>
            <p>
              Permanently deletes your account, preferences, saved jobs, alerts and Telegram link.
              This cannot be undone.
            </p>
            <button
              type="button"
              className="button button--danger"
              onClick={() => dialog.current?.showModal()}
            >
              Delete my account
            </button>
          </section>
        </div>
      </div>

      <dialog ref={dialog} aria-labelledby="confirm-delete-title">
        <form
          className="form"
          onSubmit={async (event) => {
            event.preventDefault();
            const password = String(new FormData(event.currentTarget).get("password") ?? "");
            setDeleteError(null);
            try {
              await api("me", { method: "DELETE", body: { password } });
              await authAction("logout").catch(() => null);
              router.push("/");
              router.refresh();
            } catch (caught) {
              setDeleteError(errorMessage(caught));
            }
          }}
        >
          <h2 id="confirm-delete-title">Delete your account?</h2>
          <p>Enter your password to confirm.</p>
          <Status message={deleteError} tone="error" />
          <div className="field">
            <label htmlFor="delete-password">Password</label>
            <input
              id="delete-password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
          </div>
          <div className="row">
            <button type="submit" className="button button--danger">
              Delete permanently
            </button>
            <button
              type="button"
              className="button button--secondary"
              onClick={() => dialog.current?.close()}
            >
              Cancel
            </button>
          </div>
        </form>
      </dialog>
    </div>
  );
}
