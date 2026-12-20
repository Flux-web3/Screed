import type { Metadata } from "next";
import type { ReactNode } from "react";

import { requireAdminUi } from "@/lib/api/admin-server";

/** Operator console: off unless SCREED_ADMIN_UI_ENABLED=true, never indexed, never cached. */
export const metadata: Metadata = {
  title: { default: "Operator console", template: "%s · Operator console" },
  robots: { index: false, follow: false },
};
export const dynamic = "force-dynamic";

export default function AdminLayout({ children }: { children: ReactNode }) {
  requireAdminUi();
  return <div className="admin">{children}</div>;
}
