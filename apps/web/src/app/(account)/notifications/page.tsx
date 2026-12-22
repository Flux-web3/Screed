import Link from "next/link";

import { AlertSettingsForm } from "@/components/AlertSettingsForm";
import { Pagination } from "@/components/Pagination";
import { SourceCredit } from "@/components/SourceCredit";
import { me } from "@/lib/api/server";
import { formatDateTime, humanize } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, type RawParams } from "@/lib/search";

export const metadata = { title: "Alerts" };

const KINDS: Record<string, string> = {
  new_match: "New match",
  job_reopened: "Reopened job",
  job_updated: "Updated job",
};

export default async function NotificationsPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/notifications");
  const raw = await searchParams;
  const query = new URLSearchParams({ limit: "20" });
  if (typeof raw.cursor === "string" && raw.cursor.length <= 500) query.set("cursor", raw.cursor);
  const [settings, history, telegram] = await Promise.all([
    me.alertSettings(),
    me.notifications(query),
    me.telegram(),
  ]);
  return (
    <>
      <h1>Job alerts</h1>
      <AlertSettingsForm settings={settings} telegramLinked={telegram.linked} />
      <section aria-labelledby="history-title" style={{ marginTop: 32 }}>
        <h2 id="history-title">Alert history</h2>
        {history.items.length === 0 ? (
          <p className="card">No alerts yet.</p>
        ) : (
          <>
            <div style={{ overflowX: "auto" }}>
              <table className="card" style={{ width: "100%", borderCollapse: "collapse" }}>
                <caption className="visually-hidden">Your alerts, newest first</caption>
                <thead>
                  <tr>
                    <th scope="col" style={{ textAlign: "left" }}>
                      Job
                    </th>
                    <th scope="col" style={{ textAlign: "left" }}>
                      Type
                    </th>
                    <th scope="col" style={{ textAlign: "left" }}>
                      Score
                    </th>
                    <th scope="col" style={{ textAlign: "left" }}>
                      Status
                    </th>
                    <th scope="col" style={{ textAlign: "left" }}>
                      When
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {history.items.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <Link href={`/jobs/${item.job_id}`}>{item.job_title ?? "Job"}</Link>
                        {item.company ? <div className="small muted">{item.company}</div> : null}
                        {item.source_credit ? (
                          <div className="small muted">
                            <SourceCredit credit={item.source_credit} />
                          </div>
                        ) : null}
                      </td>
                      <td>
                        {KINDS[item.kind] ?? humanize(item.kind)}
                        {item.changes?.length ? (
                          <div className="small muted">Changed: {item.changes.join(", ")}</div>
                        ) : null}
                      </td>
                      <td>{item.score}</td>
                      <td>{humanize(item.status)}</td>
                      <td>{formatDateTime(item.sent_at ?? item.scheduled_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              isFirst={!query.has("cursor")}
              firstHref="/notifications"
              nextHref={
                history.next_cursor
                  ? pageHref("/notifications", new URLSearchParams(), history.next_cursor)
                  : null
              }
            />
          </>
        )}
      </section>
    </>
  );
}
