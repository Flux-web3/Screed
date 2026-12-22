"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export const ACCOUNT_GROUPS = [
  {
    label: "Discover",
    items: [
      { href: "/dashboard", label: "For you", hint: "Your matches" },
      { href: "/jobs", label: "Search", hint: "All open jobs" },
      { href: "/saved", label: "Saved", hint: "Jobs you kept" },
      { href: "/searches", label: "Searches", hint: "Saved searches and alerts" },
    ],
  },
  {
    label: "Career",
    items: [
      { href: "/applications", label: "Applications", hint: "Pipeline and follow-ups" },
      { href: "/prep", label: "Interview prep", hint: "Plans and practice" },
      { href: "/documents", label: "Documents", hint: "Resumes and cover letters" },
      { href: "/profile", label: "Profile", hint: "Experience and skills" },
    ],
  },
  {
    label: "Settings",
    items: [
      { href: "/preferences", label: "Preferences", hint: "What you are looking for" },
      { href: "/notifications", label: "Alerts", hint: "Telegram alert settings" },
      { href: "/telegram", label: "Telegram", hint: "Connection status" },
      { href: "/account", label: "Account", hint: "Export, delete, sign out" },
    ],
  },
] as const;

function current(pathname: string, href: string) {
  return pathname === href || pathname.startsWith(`${href}/`) ? "page" : undefined;
}

export function AccountTabs() {
  const pathname = usePathname();
  return (
    <nav aria-label="Your account" className="account-nav">
      <div className="account-nav__groups">
        {ACCOUNT_GROUPS.map((group) => (
          <div
            key={group.label}
            className="account-nav__group"
            role="group"
            aria-label={group.label}
          >
            <span className="account-nav__label" aria-hidden="true">
              {group.label}
            </span>
            {group.items.map((item) => (
              <Link key={item.href} href={item.href} aria-current={current(pathname, item.href)}>
                {item.label}
              </Link>
            ))}
          </div>
        ))}
      </div>
    </nav>
  );
}
