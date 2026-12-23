"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Brand } from "./Brand";

/** Header of the public pages. Signed-in pages use the workspace frame instead. */
export function SiteHeader({ signedIn }: { signedIn: boolean }) {
  const pathname = usePathname();
  // The menu closes on navigation: it is open only for the page it was opened on.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === pathname;
  const current = (href: string) =>
    pathname === href || pathname.startsWith(`${href}/`) ? "page" : undefined;
  return (
    <header className="site-header">
      <div className="container site-header__bar">
        <Brand />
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
            <li>
              <Link href="/jobs" aria-current={current("/jobs")}>
                Find jobs
              </Link>
            </li>
            <li>
              <Link href="/#how">How it works</Link>
            </li>
            {signedIn ? (
              <li>
                <Link href="/dashboard" className="button button--small">
                  Open dashboard
                </Link>
              </li>
            ) : (
              <>
                <li>
                  <Link href="/login" aria-current={current("/login")}>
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
