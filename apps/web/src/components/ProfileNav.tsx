"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/profile", label: "Overview" },
  { href: "/profile/resume", label: "Resume import" },
  { href: "/profile/experience", label: "Experience & education" },
  { href: "/profile/skills", label: "Skills" },
  { href: "/profile/preferences", label: "Career preferences" },
  { href: "/profile/insights", label: "Insights" },
];

export function ProfileNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Profile sections">
      <ul className="tags" style={{ marginBottom: 16 }}>
        {LINKS.map((link) => {
          const current =
            link.href === "/profile"
              ? pathname === "/profile"
              : pathname === link.href || pathname.startsWith(`${link.href}/`);
          return (
            <li key={link.href}>
              <Link
                href={link.href}
                className={current ? "tag tag--nav badge--strong" : "tag tag--nav"}
                aria-current={current ? "page" : undefined}
              >
                {link.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
