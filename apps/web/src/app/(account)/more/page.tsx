import Link from "next/link";
import { cookies } from "next/headers";

import { Icon } from "@/components/Icon";
import { LogoutButton } from "@/components/LogoutButton";
import { ThemeToggle } from "@/components/ThemeToggle";
import { PageHead } from "@/components/ui";
import { AREAS, HUB_GROUPS } from "@/lib/account-nav";
import { requireAccount } from "@/lib/guard";
import { THEME_COOKIE, parseTheme } from "@/lib/theme";

export const metadata = { title: "More" };

/** Everything in one place: the "More" tab on phones and in the Mini App. */
export default async function MorePage() {
  const account = await requireAccount("/more");
  const theme = parseTheme((await cookies()).get(THEME_COOKIE)?.value);
  return (
    <div className="stack stack--loose narrow">
      <PageHead title="More" />
      {account.roles.includes("owner") ? (
        <div className="more-grid">
          <Link href="/owner">
            <Icon name="home" />
            <span>
              Owner’s dashboard
              <small>Accounts and application links</small>
            </span>
            <Icon name="chevron" />
          </Link>
        </div>
      ) : null}
      {HUB_GROUPS.map((group) => (
        <section key={group.label} className="stack stack--tight" aria-labelledby={group.label}>
          <h2 id={group.label}>{group.label}</h2>
          <div className="more-grid">
            {group.areas
              .map((key) => AREAS.find((area) => area.key === key)!)
              // A group of one area lists its sections; otherwise its areas.
              .flatMap((area) =>
                group.areas.length === 1 && area.sections.length
                  ? area.sections.map((s) => ({ ...s, icon: area.key }))
                  : [{ ...area, icon: area.key }],
              )
              .map((item) => (
                <Link key={item.href} href={item.href}>
                  <Icon name={item.icon} />
                  <span>
                    {item.label}
                    <small>{item.hint}</small>
                  </span>
                  <Icon name="chevron" />
                </Link>
              ))}
          </div>
        </section>
      ))}
      <div className="row row--between more-foot">
        <ThemeToggle initial={theme} />
        <LogoutButton className="button button--secondary" />
      </div>
    </div>
  );
}
