import type { ReactNode } from "react";

const PATHS = {
  home: (
    <>
      <path d="M12 3 20 7.6v8.8L12 21l-8-4.6V7.6z" />
      <path d="M12 12v9M12 12l8-4.4M12 12 4 7.6" />
    </>
  ),
  discover: (
    <>
      <circle cx="11" cy="11" r="7" />
      <path d="m20.5 20.5-4.6-4.6M11 8v6M8 11h6" />
    </>
  ),
  applications: <path d="M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v5h-4z" />,
  prep: (
    <>
      <path d="M4 5h16v11H11l-4 4v-4H4z" />
      <path d="M8.5 10.5h7" />
    </>
  ),
  documents: (
    <>
      <path d="M6 3h8l4 4v14H6z" />
      <path d="M14 3v4h4M9 12h6M9 16h6" />
    </>
  ),
  share: (
    <>
      <circle cx="6" cy="12" r="2.4" />
      <circle cx="17.5" cy="5.5" r="2.4" />
      <circle cx="17.5" cy="18.5" r="2.4" />
      <path d="m8.1 10.8 7.3-4.1M8.1 13.2l7.3 4.1" />
    </>
  ),
  profile: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4.5 20.5c.8-3.8 3.7-6 7.5-6s6.7 2.2 7.5 6" />
    </>
  ),
  settings: (
    <>
      <path d="M4 7h9M17 7h3M4 17h3M11 17h9" />
      <circle cx="15" cy="7" r="2" />
      <circle cx="9" cy="17" r="2" />
    </>
  ),
  search: (
    <>
      <circle cx="11" cy="11" r="7" />
      <path d="m20.5 20.5-4.6-4.6" />
    </>
  ),
  dots: <path d="M5.5 12h.01M12 12h.01M18.5 12h.01" strokeWidth="2.6" />,
  account: (
    <>
      <path d="M12 3 20 7.6v8.8L12 21l-8-4.6V7.6z" />
      <circle cx="12" cy="10" r="2.4" />
      <path d="M7.8 17c.8-2 2.3-3 4.2-3s3.4 1 4.2 3" />
    </>
  ),
  exit: <path d="M10 4H5v16h5M14 8l4 4-4 4M18 12H9" />,
  alerts: (
    <>
      <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z" />
      <path d="M10 21h4" />
    </>
  ),
  telegram: <path d="m21 4-3 16-6-4.5L9 18l-.5-5L18 6 6 12l-3.5-1.4z" />,
  more: <path d="M4 7h16M4 12h16M4 17h16" />,
  chevron: <path d="m9 6 6 6-6 6" />,
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4" />
    </>
  ),
  moon: <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" />,
  system: (
    <>
      <rect x="4" y="5" width="16" height="11" rx="1.5" />
      <path d="M9 20h6M12 16v4" />
    </>
  ),
  close: <path d="M6 6l12 12M18 6 6 18" />,
  bookmark: <path d="M6 4h12v16l-6-4-6 4z" />,
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof PATHS;

/** Decorative line icon; the text next to it carries the meaning. */
export function Icon({ name, small = false }: { name: IconName; small?: boolean }) {
  return (
    <svg
      className={small ? "icon icon--sm" : "icon"}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}
