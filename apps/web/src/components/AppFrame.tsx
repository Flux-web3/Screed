"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";

import { AREAS, areaFor, isWorkspace, sectionFor, type Area } from "@/lib/account-nav";
import type { Theme } from "@/lib/theme";

import { Brand } from "./Brand";
import { Icon, type IconName } from "./Icon";
import { LogoutButton } from "./LogoutButton";
import { SiteFooter } from "./SiteFooter";
import { SiteHeader } from "./SiteHeader";
import { ThemeToggle } from "./ThemeToggle";

/**
 * One frame for the whole product. Visitors get the public header; signed-in
 * pages get the workspace: a sidebar on desktop, and a tab bar on phones and in
 * the Telegram Mini App.
 */
export function AppFrame({
  signedIn,
  theme,
  children,
}: {
  signedIn: boolean;
  theme: Theme;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const workspace = isWorkspace(pathname, signedIn);
  const area = workspace ? areaFor(pathname) : null;
  return (
    <div className="frame" data-frame={workspace ? "workspace" : "site"}>
      {workspace ? <Sidebar area={area} theme={theme} /> : <SiteHeader signedIn={signedIn} />}
      <div className="frame__main">
        {workspace ? (
          <header className="mobile-bar">
            <Brand href="/dashboard" label="SCREED dashboard" />
          </header>
        ) : null}
        {area?.sections.length ? <SectionNav area={area} pathname={pathname} /> : null}
        <main id="main" tabIndex={-1}>
          <div className="container page-enter" key={pathname}>
            {children}
          </div>
        </main>
        <SiteFooter workspace={workspace} />
      </div>
      {workspace ? <TabBar area={area} /> : null}
    </div>
  );
}

function Sidebar({ area, theme }: { area: Area | null; theme: Theme }) {
  return (
    <div className="sidebar">
      <Brand href="/dashboard" label="SCREED dashboard" />
      <nav aria-label="Workspace">
        <ul className="sidebar__nav">
          {AREAS.map((item) => (
            <li key={item.key} className={item.key === "profile" ? "sidebar__gap" : undefined}>
              <Link href={item.href} aria-current={item === area ? "page" : undefined}>
                <Icon name={item.key} />
                {item.label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <div className="sidebar__foot">
        <ThemeToggle initial={theme} />
        <LogoutButton />
      </div>
    </div>
  );
}

/** The current area's sections: one row, never nested. */
function SectionNav({ area, pathname }: { area: Area; pathname: string }) {
  const current = sectionFor(area, pathname);
  const list = useRef<HTMLUListElement>(null);
  // On a phone the row scrolls sideways: bring the current section into view.
  useEffect(() => {
    const row = list.current;
    const active = row?.querySelector<HTMLElement>("[aria-current]");
    if (row && active)
      row.scrollLeft = active.offsetLeft - (row.clientWidth - active.offsetWidth) / 2;
  }, [pathname]);
  return (
    <nav className="section-nav" aria-label={`${area.label} sections`}>
      <ul ref={list}>
        {area.sections.map((section) => (
          <li key={section.href}>
            <Link href={section.href} aria-current={section === current ? "page" : undefined}>
              {section.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

const TABS: { href: string; label: string; icon: IconName; areas: Area["key"][] }[] = [
  { href: "/dashboard", label: "Home", icon: "home", areas: ["home"] },
  { href: "/matches", label: "Discover", icon: "discover", areas: ["discover"] },
  { href: "/applications", label: "Applications", icon: "applications", areas: ["applications"] },
  { href: "/prep", label: "Prepare", icon: "prep", areas: ["prep"] },
  { href: "/more", label: "More", icon: "more", areas: ["documents", "profile", "settings"] },
];

/** Bottom navigation for phones and the Telegram Mini App. */
function TabBar({ area }: { area: Area | null }) {
  const pathname = usePathname();
  return (
    <nav className="tabbar" aria-label="SCREED">
      {TABS.map((tab) => {
        const current = area ? tab.areas.includes(area.key) : pathname === tab.href;
        return (
          <Link key={tab.href} href={tab.href} aria-current={current ? "page" : undefined}>
            <Icon name={tab.icon} />
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
