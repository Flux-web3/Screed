import Link from "next/link";

import { AlertSettingsForm } from "@/components/AlertSettingsForm";
import { Fold } from "@/components/Fold";
import { Pagination } from "@/components/Pagination";
import { SourceCredit } from "@/components/SourceCredit";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { When } from "@/components/When";
import { humanize } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";
import { pageHref, type RawParams } from "@/lib/search";

export const metadata = { title: "Alerts" };

const KINDS: Record<string, string> = {
  new_match: "Match found",
  job_reopened: "Reopened job",
  job_updated: "Updated job",
};

export default async function NotificationsPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/notifications", searchParams);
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
      <PageHead
        title="Job alerts"
        lede="SCREED messages you on Telegram when an open job clears your minimum score. Every alert is listed below."
      />
      <AlertSettingsForm settings={settings} telegramLinked={telegram.linked} />
      <section className="stack section-gap" aria-labelledby="history-title">
        <Fold id="history-title" title="Alert history">
          {history.items.length === 0 ? (
            <p className="muted">
              No alerts yet. They appear here once SCREED sends the first one.
            </p>
          ) : (
            <>
              <div
                className="panel panel--flush table-wrap"
                role="region"
                aria-labelledby="history-title"
                tabIndex={0}
              >
                <table className="table--stack">
                  <caption className="visually-hidden">Your alerts, newest first</caption>
                  <thead>
                    <tr>
                      <th scope="col">Job</th>
                      <th scope="col">Type</th>
                      <th scope="col">Score</th>
                      <th scope="col">Status</th>
                      <th scope="col">When</th>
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
                        <td className="num" data-label="Score">
                          {item.score}
                        </td>
                        <td>{humanize(item.status)}</td>
                        <td>
                          <When iso={item.sent_at ?? item.scheduled_at} />
                        </td>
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
        </Fold>
      </section>
    </>
  );
}
