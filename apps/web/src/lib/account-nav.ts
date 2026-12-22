/** Account areas, grouped. Shared by the website tabs, the Mini App "More" hub and tests. */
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
