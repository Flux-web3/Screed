"use client";

import { useOffline } from "next/offline";

/** Says when the connection is lost. Whatever was tapped finishes once it returns. */
export function ConnectionNotice() {
  const offline = useOffline();
  return (
    <div className="connection" aria-live="polite">
      {offline ? (
        <p>
          <span className="spinner" aria-hidden="true" />
          No connection. SCREED will carry on when it returns.
        </p>
      ) : null}
    </div>
  );
}
