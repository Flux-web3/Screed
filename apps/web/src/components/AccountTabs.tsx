"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { ACCOUNT_GROUPS } from "@/lib/account-nav";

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
