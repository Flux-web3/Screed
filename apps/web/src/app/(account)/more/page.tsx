import Link from "next/link";

import { ACCOUNT_GROUPS } from "@/components/AccountTabs";
import { requireAccount } from "@/lib/guard";

export const metadata = { title: "More" };

/** Everything in one place: the Mini App's "More" tab, also reachable on the website. */
export default async function MorePage() {
  await requireAccount("/more");
  return (
    <>
      <h1>SCREED</h1>
      {ACCOUNT_GROUPS.map((group) => (
        <section key={group.label} aria-labelledby={`more-${group.label}`}>
          <h2 id={`more-${group.label}`} className="section-head">
            {group.label}
          </h2>
          <div className="more-grid">
            {group.items.map((item) => (
              <Link key={item.href} href={item.href}>
                {item.label}
                <span>{item.hint}</span>
              </Link>
            ))}
          </div>
        </section>
      ))}
    </>
  );
}
