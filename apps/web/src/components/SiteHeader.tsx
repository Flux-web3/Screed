"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { LogoutButton } from "./LogoutButton";

const PUBLIC = [{ href: "/jobs", label: "Find jobs" }];
const PRIVATE = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/saved", label: "Saved" },
  { href: "/preferences", label: "Preferences" },
  { href: "/notifications", label: "Alerts" },
  { href: "/account", label: "Account" },
];

export function SiteHeader({ signedIn }: { signedIn: boolean }) {
  const pathname = usePathname();
  // The menu closes on navigation: it is open only for the page it was opened on.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === pathname;
  const links = signedIn ? [...PUBLIC, ...PRIVATE] : PUBLIC;
  return (
    <header className="site-header">
      <div className="container site-header__bar">
        <Link href="/" className="brand" aria-label="SCREED home">
          SCREED
        </Link>
        <button
          type="button"
          className="button button--secondary button--small nav-toggle"
          aria-expanded={open}
          aria-controls="site-nav"
          onClick={() => setOpenOn(open ? null : pathname)}
        >
          Menu
        </button>
        <nav id="site-nav" className="nav" aria-label="Main" data-open={open}>
          <ul>
            {links.map((link) => (
              <li key={link.href}>
                <Link
                  href={link.href}
                  aria-current={
                    pathname === link.href || pathname.startsWith(`${link.href}/`)
                      ? "page"
                      : undefined
                  }
                >
                  {link.label}
                </Link>
              </li>
            ))}
            {signedIn ? (
              <li>
                <LogoutButton />
              </li>
            ) : (
              <>
                <li>
                  <Link href="/login" aria-current={pathname === "/login" ? "page" : undefined}>
                    Sign in
                  </Link>
                </li>
                <li>
                  <Link href="/register" className="button button--small">
                    Create account
                  </Link>
                </li>
              </>
            )}
          </ul>
        </nav>
      </div>
    </header>
  );
}
