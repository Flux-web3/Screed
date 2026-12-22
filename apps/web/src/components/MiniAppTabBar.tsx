"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const icon = (d: ReactNode) => (
  <svg
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    {d}
  </svg>
);

const TABS = [
  {
    href: "/dashboard",
    label: "For you",
    match: ["/dashboard"],
    icon: icon(<path d="M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.4 6.7 19.4l1.2-6L3.4 9.3l6-.7z" />),
  },
  {
    href: "/jobs",
    label: "Search",
    match: ["/jobs", "/companies"],
    icon: icon(
      <>
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </>,
    ),
  },
  {
    href: "/saved",
    label: "Saved",
    match: ["/saved", "/searches"],
    icon: icon(<path d="M6 3h12v18l-6-4-6 4z" />),
  },
  {
    href: "/applications",
    label: "Applied",
    match: ["/applications"],
    icon: icon(
      <>
        <rect x="4" y="4" width="16" height="17" rx="2" />
        <path d="M8 9h8M8 13h8M8 17h5" />
      </>,
    ),
  },
  {
    href: "/more",
    label: "More",
    match: [
      "/more",
      "/prep",
      "/documents",
      "/profile",
      "/preferences",
      "/notifications",
      "/telegram",
      "/account",
    ],
    icon: icon(
      <>
        <circle cx="5" cy="12" r="1.5" />
        <circle cx="12" cy="12" r="1.5" />
        <circle cx="19" cy="12" r="1.5" />
      </>,
    ),
  },
];

/** Bottom navigation, shown only inside the Telegram Mini App (CSS-gated). */
export function MiniAppTabBar() {
  const pathname = usePathname();
  return (
    <nav className="tabbar" aria-label="SCREED">
      {TABS.map((tab) => (
        <Link
          key={tab.href}
          href={tab.href}
          aria-current={
            tab.match.some((m) => pathname === m || pathname.startsWith(`${m}/`))
              ? "page"
              : undefined
          }
        >
          {tab.icon}
          {tab.label}
        </Link>
      ))}
    </nav>
  );
}
