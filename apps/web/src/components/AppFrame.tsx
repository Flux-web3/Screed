"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import {
  AREAS,
  areaFor,
  isWorkspace,
  sectionFor,
  type Area,
  type Section,
} from "@/lib/account-nav";
import { haptic } from "@/lib/telegram";
import type { Theme } from "@/lib/theme";

import { Brand } from "./Brand";
import { CommandButton, CommandMenu } from "./CommandMenu";
import { Icon, type IconName } from "./Icon";
import { LogoutButton } from "./LogoutButton";
import { Pop } from "./Pop";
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
          <header className="topbar" data-sections={Boolean(area?.sections.length)}>
            <Brand href="/dashboard" label="SCREED dashboard" />
            {area?.sections.length ? <SectionNav area={area} pathname={pathname} /> : null}
            <CommandButton className="icon-button">
              <Icon name="search" />
              <span className="visually-hidden">Search SCREED</span>
            </CommandButton>
          </header>
        ) : null}
        <main id="main" tabIndex={-1}>
          <div className="container page-enter" key={pathname}>
            {children}
          </div>
        </main>
        <SiteFooter workspace={workspace} />
      </div>
      {workspace ? <TabBar area={area} /> : null}
      {workspace ? <CommandMenu /> : null}
    </div>
  );
}

function Sidebar({ area, theme }: { area: Area | null; theme: Theme }) {
  return (
    <div className="sidebar">
      <Brand href="/dashboard" label="SCREED dashboard" />
      <CommandButton className="sidebar__button sidebar__search">
        <Icon name="search" />
        Search
        <kbd aria-hidden="true">Ctrl K</kbd>
      </CommandButton>
      <nav aria-label="Workspace">
        <ul className="sidebar__nav">
          {AREAS.map((item) => (
            <li key={item.key} className={item.key === "documents" ? "sidebar__gap" : undefined}>
              <Link href={item.href} aria-current={item === area ? "page" : undefined}>
                <Icon name={item.key} />
                {item.label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <div className="sidebar__foot">
        <Pop
          className="pop--up"
          panelClassName="menu"
          label={
            <>
              <Icon name="account" />
              Account
            </>
          }
        >
          <Link href="/account">
            <Icon name="settings" />
            Account settings
          </Link>
          <Link href="/notifications">
            <Icon name="alerts" />
            Alerts
          </Link>
          <Link href="/telegram">
            <Icon name="telegram" />
            Telegram
          </Link>
          <hr />
          <ThemeToggle initial={theme} />
          <hr />
          <LogoutButton className="" icon />
        </Pop>
      </div>
    </div>
  );
}

/**
 * The current area's sections: one row, never nested. A phone has no room for a
 * long row, and one that scrolls sideways hides what is in it: there the first
 * ones stay in view and the rest open from a menu that names the current one.
 */
function SectionNav({ area, pathname }: { area: Area; pathname: string }) {
  const current = sectionFor(area, pathname);
  const shown = area.sections.length > (area.phoneTabs ?? 2) + 1 ? (area.phoneTabs ?? 2) : 3;
  const rest = area.sections.slice(shown);
  const inRest = current !== null && rest.includes(current);
  const link = (section: Section) => (
    <Link
      key={section.href}
      href={section.href}
      aria-current={section === current ? "page" : undefined}
    >
      {section.label}
    </Link>
  );
  return (
    <nav className="section-nav" aria-label={`${area.label} sections`}>
      <ul data-in-rest={inRest}>
        {area.sections.map((section, index) => (
          <li key={section.href} className={index >= shown ? "section-nav__rest" : undefined}>
            {link(section)}
          </li>
        ))}
      </ul>
      {rest.length ? (
        <Pop
          key={pathname}
          className="pop--end section-nav__more"
          panelClassName="menu"
          active={inRest}
          label={
            <span>
              {inRest ? current.label : "More"}
              <span className="visually-hidden">
                {inRest ? " (current section), more sections" : " sections"}
              </span>
            </span>
          }
        >
          {area.sections.slice(1).map(link)}
        </Pop>
      ) : null}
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
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={current ? "page" : undefined}
            onClick={() => haptic("select")}
          >
            <Icon name={tab.icon} />
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
