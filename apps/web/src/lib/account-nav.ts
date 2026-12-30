/**
 * The workspace map: seven areas, each with at most one row of sections.
 * Drives the desktop sidebar, the section tabs, the phone and Mini App tab bar
 * and the "More" hub, so every surface agrees on where things live.
 */
export type Section = { href: string; label: string; hint: string; also?: string[] };
export type Area = {
  key: "home" | "discover" | "applications" | "prep" | "documents" | "profile" | "settings";
  label: string;
  href: string;
  hint: string;
  match: string[];
  /** How many sections a phone shows as tabs before the menu with the rest. */
  phoneTabs?: number;
  sections: Section[];
};

export const AREAS: Area[] = [
  {
    key: "home",
    label: "Dashboard",
    href: "/dashboard",
    hint: "Where things stand and what to do next",
    match: ["/dashboard", "/onboarding"],
    sections: [],
  },
  {
    key: "discover",
    label: "Discover",
    href: "/matches",
    hint: "Matches, search and saved jobs",
    match: [
      "/matches",
      "/jobs",
      "/companies",
      "/saved",
      "/searches",
      "/viewed",
      "/not-interested",
      "/hidden",
    ],
    sections: [
      { href: "/matches", label: "Matches", hint: "Open jobs ranked for you" },
      { href: "/jobs", label: "Search jobs", hint: "Every open job", also: ["/companies"] },
      { href: "/saved", label: "Saved jobs", hint: "Jobs you kept" },
      { href: "/searches", label: "Saved searches", hint: "Searches with alerts" },
      { href: "/viewed", label: "Viewed jobs", hint: "Jobs you have opened" },
      { href: "/not-interested", label: "Not interested", hint: "Jobs not to recommend" },
      { href: "/hidden", label: "Hidden jobs", hint: "Jobs you removed from your lists" },
    ],
  },
  {
    key: "applications",
    label: "Applications",
    href: "/applications",
    hint: "Pipeline, interviews and follow-ups",
    match: ["/applications"],
    sections: [
      { href: "/applications", label: "Pipeline", hint: "Every application by stage" },
      { href: "/applications/calendar", label: "Calendar", hint: "Every date in one place" },
      {
        href: "/applications/offers",
        label: "Offers",
        hint: "What employers offered, side by side",
      },
      { href: "/applications/interviews", label: "Interviews", hint: "Every interview to come" },
      { href: "/applications/follow-ups", label: "Follow-ups", hint: "Who to write to, and when" },
      { href: "/applications/analytics", label: "Analytics", hint: "Response and interview rates" },
    ],
  },
  {
    key: "prep",
    label: "Interview prep",
    href: "/prep",
    hint: "Plans, answers and practice",
    match: ["/prep"],
    sections: [
      { href: "/prep", label: "Plans", hint: "Preparation for each role" },
      { href: "/prep/answers", label: "Answer library", hint: "Your STAR answers" },
      { href: "/prep/practice", label: "Practice", hint: "Written practice sessions" },
    ],
  },
  {
    key: "documents",
    label: "Documents",
    href: "/documents",
    hint: "Resumes and cover letters",
    match: ["/documents"],
    sections: [],
  },
  {
    key: "profile",
    label: "Profile",
    href: "/profile",
    hint: "Experience, skills and job targets",
    match: ["/profile", "/preferences"],
    phoneTabs: 1,
    sections: [
      { href: "/profile", label: "Profile overview", hint: "What is complete and what is missing" },
      { href: "/profile/resume", label: "Resume import", hint: "Fill your profile from a file" },
      {
        href: "/profile/experience",
        label: "Experience and education",
        hint: "Roles, study, projects, languages",
      },
      { href: "/profile/skills", label: "Skills", hint: "Skills and their evidence" },
      {
        href: "/profile/preferences",
        label: "Career preferences",
        hint: "Target roles and availability",
        also: ["/preferences"],
      },
      { href: "/profile/insights", label: "Insights", hint: "Skills in demand for your targets" },
    ],
  },
  {
    key: "settings",
    label: "Settings",
    href: "/account",
    hint: "Alerts, Telegram and your account",
    match: ["/account", "/notifications", "/telegram"],
    sections: [
      { href: "/account", label: "Account", hint: "Sign-in, export and deletion" },
      { href: "/notifications", label: "Alerts", hint: "What reaches you, and when" },
      { href: "/telegram", label: "Telegram", hint: "Connection status" },
    ],
  },
];

const within = (pathname: string, base: string) =>
  pathname === base || pathname.startsWith(`${base}/`);

/** Pages a tab opens. There is nothing above them to go back to. */
export const TAB_ROOTS = ["/dashboard", "/matches", "/applications", "/prep", "/more"];

export function areaFor(pathname: string): Area | null {
  return AREAS.find((area) => area.match.some((m) => within(pathname, m))) ?? null;
}

/** The section a page belongs to: the most specific one wins. */
export function sectionFor(area: Area, pathname: string): Section | null {
  const hits = area.sections.filter((s) =>
    [s.href, ...(s.also ?? [])].some((base) => within(pathname, base)),
  );
  return hits.sort((a, b) => b.href.length - a.href.length)[0] ?? null;
}

/** Public pages keep the public header even for signed-in visitors. */
const PUBLIC_PAGES = [
  "/login",
  "/register",
  "/auth",
  "/miniapp",
  "/privacy",
  "/terms",
  "/support",
  "/admin",
];

export function isWorkspace(pathname: string, signedIn: boolean): boolean {
  return signedIn && pathname !== "/" && !PUBLIC_PAGES.some((p) => within(pathname, p));
}

/** The "More" hub: everything, grouped by what it is for. */
export const HUB_GROUPS: { label: string; areas: Area["key"][] }[] = [
  { label: "Career", areas: ["profile", "documents", "applications", "prep"] },
  { label: "Settings", areas: ["settings"] },
  { label: "Discover", areas: ["discover"] },
];
