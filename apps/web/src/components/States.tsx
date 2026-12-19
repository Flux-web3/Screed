"use client";

import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <section className="card empty-state" aria-live="polite">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const router = useRouter();
  return (
    <section className="notice notice--error" role="alert">
      <p>{message}</p>
      <button
        type="button"
        className="button button--secondary button--small"
        onClick={() => (onRetry ? onRetry() : router.refresh())}
      >
        Try again
      </button>
    </section>
  );
}

export function LoadingList({ label = "Loading", count = 3 }: { label?: string; count?: number }) {
  return (
    <div role="status" aria-live="polite">
      <span className="visually-hidden">{label}…</span>
      <ul className="list-plain job-list" aria-hidden="true">
        {Array.from({ length: count }, (_, index) => (
          <li key={index} className="skeleton" />
        ))}
      </ul>
    </div>
  );
}

/** Polite live region for form outcomes. */
export function Status({
  message,
  tone = "success",
}: {
  message: string | null;
  tone?: "success" | "error";
}) {
  return (
    <div aria-live="polite" role={tone === "error" ? "alert" : "status"}>
      {message ? <p className={`notice notice--${tone}`}>{message}</p> : null}
    </div>
  );
}
