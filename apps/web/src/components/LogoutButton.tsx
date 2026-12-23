"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { authAction } from "@/lib/client";

import { Icon } from "./Icon";

export function LogoutButton({
  className = "linklike",
  icon = false,
}: {
  className?: string;
  icon?: boolean;
}) {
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
      {icon ? <Icon name="exit" /> : null}
      {busy ? "Signing out…" : "Sign out"}
    </button>
  );
}
