"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

const TABS = [
  { href: "/admin/sources", label: "Source readiness" },
  { href: "/admin/catalogue", label: "Source catalogue" },
  { href: "/admin/coverage", label: "Coverage" },
  { href: "/admin/runs", label: "Runs" },
  { href: "/admin/duplicates", label: "Duplicates" },
  { href: "/admin/reports", label: "Reports and limits" },
];

export function AdminNav() {
  const pathname = usePathname();
  const router = useRouter();

  async function signOut() {
    await fetch("/admin/session", { method: "DELETE", headers: { "X-Screed-CSRF": "1" } }).catch(
      () => null,
    );
    router.replace("/admin/login");
    router.refresh();
  }

  return (
    <nav aria-label="Operator console" className="admin-nav">
      <ul className="tabs">
        {TABS.map((tab) => (
          <li key={tab.href}>
            <Link href={tab.href} aria-current={pathname === tab.href ? "page" : undefined}>
              {tab.label}
            </Link>
          </li>
        ))}
      </ul>
      <button type="button" className="button button--secondary button--small" onClick={signOut}>
        Sign out of console
      </button>
    </nav>
  );
}
