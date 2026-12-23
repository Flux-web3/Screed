"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ApiError } from "@/lib/api/errors";
import { api, authAction, errorMessage } from "@/lib/client";

import { Status } from "./States";

function useSubmit() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, setError, run };
}

const field = (form: HTMLFormElement, name: string) => String(new FormData(form).get(name) ?? "");

export function LoginForm({ next }: { next: string }) {
  const { busy, error, run } = useSubmit();
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    void run(async () => {
      await authAction("login", { email: field(form, "email"), password: field(form, "password") });
      window.location.assign(next);
    });
  };
  return (
    <form
      className="form"
      onSubmit={onSubmit}
      noValidate={false}
      aria-describedby={error ? "login-error" : undefined}
    >
      <div id="login-error">
        <Status message={error} tone="error" />
      </div>
      <div className="field">
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" autoComplete="email" required maxLength={320} />
      </div>
      <div className="field">
        <label htmlFor="password">Password</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          maxLength={256}
        />
      </div>
      <button className="button" type="submit" disabled={busy}>
        {busy ? "Signing in…" : "Sign in"}
      </button>
      <p className="small">
        <Link href="/auth/reset-password">Forgot your password?</Link>
      </p>
    </form>
  );
}

export function RegisterForm({ minLength }: { minLength: number }) {
  const { busy, error, setError, run } = useSubmit();
  const [done, setDone] = useState<string | null>(null);
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const password = field(form, "password");
    if (password !== field(form, "confirm")) {
      setError("The passwords do not match.");
      return;
    }
    void run(async () => {
      const result = await authAction<{ message: string }>("register", {
        email: field(form, "email"),
        password,
        display_name: field(form, "display_name") || undefined,
      });
      setDone(result.message);
      form.reset();
    });
  };
  if (done) {
    return (
      <div className="stack">
        <Status message={done} />
        <Link className="button" href="/login?next=%2Fonboarding">
          Continue to sign in
        </Link>
      </div>
    );
  }
  return (
    <form className="form" onSubmit={onSubmit}>
      <Status message={error} tone="error" />
      <div className="field">
        <label htmlFor="display_name">Name (optional)</label>
        <input
          id="display_name"
          name="display_name"
          type="text"
          autoComplete="name"
          maxLength={80}
        />
      </div>
      <div className="field">
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" autoComplete="email" required maxLength={320} />
      </div>
      <div className="field">
        <label htmlFor="password">Password</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="new-password"
          required
          minLength={minLength}
          maxLength={256}
          aria-describedby="password-hint"
        />
        <span id="password-hint" className="hint">
          At least {minLength} characters.
        </span>
      </div>
      <div className="field">
        <label htmlFor="confirm">Confirm password</label>
        <input
          id="confirm"
          name="confirm"
          type="password"
          autoComplete="new-password"
          required
          minLength={minLength}
          maxLength={256}
        />
      </div>
      <button className="button" type="submit" disabled={busy}>
        {busy ? "Creating account…" : "Create account"}
      </button>
    </form>
  );
}

export function ResetRequestForm() {
  const { busy, error, run } = useSubmit();
  const [done, setDone] = useState<string | null>(null);
  return (
    <form
      className="form"
      onSubmit={(event) => {
        event.preventDefault();
        const form = event.currentTarget;
        void run(async () => {
          const result = await api<{ message: string }>("auth/password-reset/request", {
            method: "POST",
            body: { email: field(form, "email") },
          });
          setDone(result.message);
        });
      }}
    >
      <Status message={error} tone="error" />
      <Status message={done} />
      <div className="field">
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" autoComplete="email" required maxLength={320} />
      </div>
      <button className="button" type="submit" disabled={busy || Boolean(done)}>
        {busy ? "Sending…" : "Send reset link"}
      </button>
    </form>
  );
}

export function ResetConfirmForm({ token, minLength }: { token: string; minLength: number }) {
  const { busy, error, setError, run } = useSubmit();
  const [done, setDone] = useState(false);
  if (done) {
    return (
      <div className="stack">
        <Status message="Your password was changed and every session was signed out." />
        <Link className="button" href="/login?next=%2Ftelegram">
          Sign in
        </Link>
      </div>
    );
  }
  return (
    <form
      className="form"
      onSubmit={(event) => {
        event.preventDefault();
        const form = event.currentTarget;
        const password = field(form, "password");
        if (password !== field(form, "confirm")) {
          setError("The passwords do not match.");
          return;
        }
        void run(async () => {
          await api("auth/password-reset/confirm", {
            method: "POST",
            body: { token, new_password: password },
          });
          setDone(true);
        });
      }}
    >
      <Status message={error} tone="error" />
      <div className="field">
        <label htmlFor="password">New password</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="new-password"
          required
          minLength={minLength}
          maxLength={256}
        />
      </div>
      <div className="field">
        <label htmlFor="confirm">Confirm new password</label>
        <input
          id="confirm"
          name="confirm"
          type="password"
          autoComplete="new-password"
          required
          minLength={minLength}
          maxLength={256}
        />
      </div>
      <button className="button" type="submit" disabled={busy}>
        {busy ? "Saving…" : "Set new password"}
      </button>
    </form>
  );
}

export function VerifyEmail({ token }: { token: string }) {
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");
  const [message, setMessage] = useState<string | null>(null);
  if (state === "done") {
    return (
      <div className="stack">
        <Status message="Your email address is verified." />
        <Link className="button" href="/dashboard">
          Go to your dashboard
        </Link>
      </div>
    );
  }
  return (
    <div className="stack">
      <Status message={message} tone="error" />
      <p>Confirm that this email address belongs to you.</p>
      <button
        type="button"
        className="button"
        disabled={state === "busy"}
        onClick={async () => {
          setState("busy");
          try {
            await api("auth/email-verification/confirm", { method: "POST", body: { token } });
            setState("done");
          } catch (caught) {
            setState("error");
            setMessage(
              caught instanceof ApiError && caught.code === "invalid_token"
                ? "This verification link is invalid or has expired. Sign in and request a new one from your account page."
                : errorMessage(caught),
            );
          }
        }}
      >
        {state === "busy" ? "Verifying…" : "Verify my email"}
      </button>
    </div>
  );
}
