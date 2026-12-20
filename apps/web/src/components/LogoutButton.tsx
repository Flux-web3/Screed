"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { authAction } from "@/lib/client";

export function LogoutButton() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className="linklike"
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        await authAction("logout").catch(() => null);
        router.push("/");
        router.refresh();
      }}
    >
      {busy ? "Signing out…" : "Sign out"}
    </button>
  );
}
