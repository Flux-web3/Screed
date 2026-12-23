"use client";

import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <section className="empty-state" aria-live="polite">
      <svg className="empty-state__mark" viewBox="0 0 100 112" fill="none" aria-hidden="true">
        <path
          d="M50 6 94 31v50L50 106 6 81V31z"
          stroke="currentColor"
          strokeWidth="7"
          strokeDasharray="16 11"
        />
      </svg>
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

export function LoadingList({ label = "Loading", count = 4 }: { label?: string; count?: number }) {
  return (
    <div role="status" aria-live="polite">
      <span className="visually-hidden">{label}…</span>
      <div className="stack" aria-hidden="true">
        {Array.from({ length: count }, (_, index) => (
          <div key={index} className="skeleton" />
        ))}
      </div>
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
