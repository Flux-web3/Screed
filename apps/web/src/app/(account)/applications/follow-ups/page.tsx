import Link from "next/link";

import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { DateLeaf, When } from "@/components/When";
import { me } from "@/lib/api/server";
import { followUps, statusLabel } from "@/lib/applications";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Follow-ups" };

export default async function FollowUpsPage() {
  await requireLinkedAccount("/applications/follow-ups");
  // Sorted by follow-up date, applications without one last.
  const page = await me.applications(new URLSearchParams({ sort: "follow_up", limit: "200" }));
  const groups = followUps(page.items, new Date());
  return (
    <>
      <PageHead
        title="Follow-ups"
        lede="The applications you want to ask about, by date. Closed ones are left out."
      />
      {groups.length === 0 ? (
        <EmptyState title="No follow-ups planned">
          <p>
            Open one of your <Link href="/applications">applications</Link> and set a follow-up date
            there. It then appears here and in Telegram with /followups.
          </p>
        </EmptyState>
      ) : (
        <div className="stack">
          {groups.map(({ title, overdue, items }) => (
            <section key={title} aria-label={title}>
              <h2>{title}</h2>
              <ul className="agenda">
                {items.map((app) => (
                  <li key={app.id} className="with-when" data-overdue={overdue}>
                    <DateLeaf iso={app.next_follow_up_at!} />
                    <div>
                      <Link className="item__title" href={`/applications/${app.id}`}>
                        {app.job_title}, {app.company_name}
                      </Link>
                      <p className="small muted">
                        {overdue ? <span className="due">Overdue since </span> : null}
                        <When mid={overdue} iso={app.next_follow_up_at} />
                        {" · "}
                        {statusLabel(app.status)}
                      </p>
                      {app.follow_up_note ? <p className="small">{app.follow_up_note}</p> : null}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </>
  );
}
