"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const TABS = [
  { href: "/dashboard", label: "Recommendations" },
  { href: "/saved", label: "Saved jobs" },
  { href: "/applications", label: "Applications" },
  { href: "/prep", label: "Interview prep" },
  { href: "/documents", label: "Documents" },
  { href: "/profile", label: "Profile" },
  { href: "/searches", label: "Saved searches" },
  { href: "/preferences", label: "Preferences" },
  { href: "/notifications", label: "Alerts" },
  { href: "/telegram", label: "Telegram" },
  { href: "/account", label: "Account" },
];

export function AccountTabs() {
  const pathname = usePathname();
  return (
    <nav aria-label="Your account">
      <ul className="tabs">
        {TABS.map((tab) => (
          <li key={tab.href}>
            <Link
              href={tab.href}
              aria-current={
                pathname === tab.href || pathname.startsWith(`${tab.href}/`) ? "page" : undefined
              }
            >
              {tab.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
