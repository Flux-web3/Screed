"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useState } from "react";

import { api, errorMessage } from "@/lib/client";
import { ApiError } from "@/lib/api/errors";

export function SaveSearchButton({
  query,
  suggestedName,
}: {
  query: Record<string, unknown>;
  suggestedName: string;
}) {
  const here = `${usePathname()}?${useSearchParams()}`;
  const [name, setName] = useState(suggestedName.slice(0, 80));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [error, setError] = useState(false);
  return (
    <form
      className="row"
      aria-label="Save this search"
      onSubmit={async (event) => {
        event.preventDefault();
        setBusy(true);
        setMessage(null);
        setError(false);
        try {
          await api("me/saved-searches", {
            method: "POST",
            body: { name, query, alerts_enabled: true },
          });
          setMessage("Search saved. Matching jobs found from now on will be sent as alerts.");
        } catch (caught) {
          setError(true);
          if (caught instanceof ApiError && caught.status === 401) setNeedsSignIn(true);
          setMessage(errorMessage(caught));
        } finally {
          setBusy(false);
        }
      }}
    >
      <label className="visually-hidden" htmlFor="saved-search-name">
        Name for this search
      </label>
      <input
        className="grow"
        id="saved-search-name"
        value={name}
        maxLength={80}
        required
        onChange={(event) => setName(event.target.value)}
      />
      <button type="submit" className="button button--secondary" disabled={busy}>
        Save search
      </button>
      <span role="status" className="small">
        {message ? <span className={error ? "error-text" : undefined}>{message}</span> : null}
        {needsSignIn ? (
          <>
            {" "}
            <Link href={`/login?next=${encodeURIComponent(here)}`}>Sign in</Link>
          </>
        ) : null}
      </span>
    </form>
  );
}
