"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/prep", label: "Plans and interviews" },
  { href: "/prep/answers", label: "Answer library" },
  { href: "/prep/practice", label: "Practice" },
];

export function PrepNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Preparation sections">
      <ul className="tags" style={{ marginBottom: 16 }}>
        {LINKS.map((link) => {
          const current =
            link.href === "/prep"
              ? pathname === "/prep"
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
