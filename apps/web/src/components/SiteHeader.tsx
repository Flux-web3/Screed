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
          <svg className="brand__mark" viewBox="64 38 384 443" aria-hidden="true" focusable="false">
            <defs>
              <linearGradient
                id="brand-g"
                x1="60"
                y1="60"
                x2="452"
                y2="452"
                gradientUnits="userSpaceOnUse"
              >
                <stop offset="0" stopColor="#18E0FF" />
                <stop offset="0.5" stopColor="#3A6BFF" />
                <stop offset="1" stopColor="#8B3DFF" />
              </linearGradient>
              <mask id="brand-m">
                <polygon points="256,38 448,149 448,370 256,481 64,370 64,149" fill="#fff" />
                <g fill="none" stroke="#000" strokeWidth="24">
                  <polyline points="318,150 246,112 128,180 128,340 40,391" />
                  <polyline points="470,182 380,232 380,368 283,424 128,334" />
                  <polyline points="200,232 290,284 380,232" />
                </g>
              </mask>
            </defs>
            <rect x="0" y="0" width="512" height="512" fill="url(#brand-g)" mask="url(#brand-m)" />
          </svg>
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
