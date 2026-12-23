"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { authAction } from "@/lib/client";

export function LogoutButton({ className = "linklike" }: { className?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className={className}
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
