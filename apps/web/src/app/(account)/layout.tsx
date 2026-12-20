import type { Metadata } from "next";
import type { ReactNode } from "react";

import { AccountTabs } from "@/components/AccountTabs";

/** Private pages: never indexed; responses are dynamic (cookie-based) and not shared-cacheable. */
export const metadata: Metadata = { robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default function AccountLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <AccountTabs />
      {children}
    </>
  );
}
