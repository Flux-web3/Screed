"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import { ApiError } from "@/lib/api/errors";
import type { AccountOut, ProfileOut } from "@/lib/api/types";
import { api, authAction, errorMessage } from "@/lib/client";
import { splitList } from "@/lib/preferences";
import { telegramWebApp } from "@/lib/telegram";

import { Status } from "./States";

const METHODS: Record<string, string> = { telegram: "Telegram", email: "Email" };

const SIGN_IN_AGAIN = {
  website:
    "To protect your account, deleting it needs a sign-in from the last 15 minutes. Sign in again with Telegram and you will come back to this page.",
  miniapp:
    "To protect your account, deleting it needs a sign-in from the last 15 minutes. Close SCREED, open it again from the bot, then come back to this page.",
  // Signing in with Telegram would open a different, empty account.
  disconnected:
    "To protect your account, deleting it needs a recent sign-in, and this account has no way to sign in. Connect Telegram to it first and stay signed in until that is done.",
};

export function AccountPanel({ account, profile }: { account: AccountOut; profile: ProfileOut }) {
  const router = useRouter();
  const [message, setMessage] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [signInAgain, setSignInAgain] = useState<keyof typeof SIGN_IN_AGAIN | null>(null);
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

  const signOutEverywhere = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await api("auth/logout-all", { method: "POST" });
    } catch (caught) {
      setMessage({ text: errorMessage(caught), tone: "error" });
      setBusy(false);
      return;
    }
    await authAction("logout").catch(() => null); // Removes this browser's cookie.
    router.push("/");
    router.refresh();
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
              {account.email ? (
                <>
                  {account.email}{" "}
                  {account.email_verified ? (
                    <span className="badge badge--strong">Verified</span>
                  ) : (
                    <span className="badge badge--warn">Not verified</span>
                  )}
                </>
              ) : account.identities.some((i) => i.provider === "telegram") ? (
                "You sign in with Telegram. No email or password is needed."
              ) : (
                "This account has no way to sign in. Connect Telegram to it."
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
              {account.identities.map((i) => METHODS[i.provider] ?? i.provider).join(", ") ||
                "none"}
            </p>
            <button
              type="button"
              className="button button--secondary button--small tag--fit"
              disabled={busy}
              onClick={signOutEverywhere}
            >
              Sign out on all devices
            </button>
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
            const data = new FormData(event.currentTarget);
            const body = account.has_password
              ? { password: String(data.get("password") ?? "") }
              : { confirm: String(data.get("confirm") ?? "").trim() };
            setDeleteError(null);
            setDeleting(true);
            try {
              await api("me", { method: "DELETE", body });
              await authAction("logout").catch(() => null);
              router.push("/");
              router.refresh();
            } catch (caught) {
              if (caught instanceof ApiError && caught.code === "reauthentication_required") {
                setSignInAgain(
                  !account.identities.some((identity) => identity.provider === "telegram")
                    ? "disconnected"
                    : telegramWebApp()
                      ? "miniapp"
                      : "website",
                );
              } else setDeleteError(errorMessage(caught));
            } finally {
              setDeleting(false);
            }
          }}
        >
          <h2 id="confirm-delete-title">Delete your account?</h2>
          <Status message={signInAgain ? SIGN_IN_AGAIN[signInAgain] : deleteError} tone="error" />
          {account.has_password ? (
            <>
              <p>Enter your password to confirm.</p>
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
            </>
          ) : signInAgain ? null : (
            <>
              <p>
                All your devices are signed out. If you open the bot or the Mini App again later, a
                new, empty account is created.
              </p>
              <div className="field">
                <label htmlFor="delete-confirm">Type DELETE to confirm</label>
                <input
                  id="delete-confirm"
                  name="confirm"
                  type="text"
                  autoComplete="off"
                  autoCapitalize="characters"
                  pattern="\s*DELETE\s*"
                  title="Type DELETE in capital letters"
                  required
                />
              </div>
            </>
          )}
          <div className="row">
            {signInAgain === null ? (
              <button type="submit" className="button button--danger" disabled={deleting}>
                {deleting ? "Deleting…" : "Delete permanently"}
              </button>
            ) : signInAgain === "website" ? (
              <button
                type="button"
                className="button"
                onClick={async () => {
                  await authAction("logout").catch(() => null);
                  router.push("/login?next=/account");
                  router.refresh();
                }}
              >
                Sign in again
              </button>
            ) : signInAgain === "disconnected" ? (
              <Link className="button" href="/telegram">
                Connect Telegram
              </Link>
            ) : null}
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
