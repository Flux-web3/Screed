import Link from "next/link";

import type { ApplicationRate } from "@/lib/api/types";
import { STATUSES, rateText, statusLabel } from "@/lib/applications";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import type { RawParams } from "@/lib/search";

export const metadata = { title: "Application analytics" };

const DATE = /^\d{4}-\d{2}-\d{2}$/;

function Metric({
  title,
  rate,
  definition,
}: {
  title: string;
  rate: ApplicationRate;
  definition: string;
}) {
  return (
    <section className="card" aria-label={title}>
      <h2 style={{ fontSize: "1rem", marginTop: 0 }}>{title}</h2>
      <p style={{ fontSize: "1.4rem", margin: 0 }}>{rateText(rate)}</p>
      <p className="small muted">
        {rate.numerator} of {rate.denominator}. {definition}
      </p>
    </section>
  );
}

export default async function AnalyticsPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/applications/analytics");
  const raw = await searchParams;
  const query = new URLSearchParams();
  for (const key of ["start", "end"]) {
    const v = raw[key];
    if (typeof v === "string" && DATE.test(v)) query.set(key, v);
  }
  const data = await me.applicationAnalytics(query);
  const max = Math.max(1, ...data.over_time.map((w) => Number(w.applications)));
  return (
    <>
      <p>
        <Link href="/applications">← Applications</Link>
      </p>
      <h1>Your application analytics</h1>
      <p className="muted">
        Calculated only from applications you track. Rates are hidden until there is enough data to
        be meaningful.
      </p>
      <form className="card row" aria-label="Date range">
        <div className="field" style={{ marginBottom: 0 }}>
          <label htmlFor="a-start">Applied from</label>
          <input id="a-start" name="start" type="date" defaultValue={query.get("start") ?? ""} />
        </div>
        <div className="field" style={{ marginBottom: 0 }}>
          <label htmlFor="a-end">Applied to</label>
          <input id="a-end" name="end" type="date" defaultValue={query.get("end") ?? ""} />
        </div>
        <button className="button button--small" type="submit">
          Show
        </button>
        {query.size ? <Link href="/applications/analytics">All time</Link> : null}
      </form>

      {data.total === 0 ? (
        <p className="notice" style={{ marginTop: 16 }}>
          No applications in this range yet. <Link href="/applications/new">Add one</Link>.
        </p>
      ) : (
        <div className="stack" style={{ marginTop: 16 }}>
          <div className="grid-2" style={{ gap: 12 }}>
            <section className="card" aria-label="Totals">
              <h2 style={{ fontSize: "1rem", marginTop: 0 }}>Applications</h2>
              <p style={{ fontSize: "1.4rem", margin: 0 }}>{data.total}</p>
              <ul className="list-plain small">
                {STATUSES.map((s) => (
                  <li key={s}>
                    {statusLabel(s)}: {data.by_status[s] ?? 0}
                  </li>
                ))}
              </ul>
            </section>
            <section className="card" aria-label="Now">
              <h2 style={{ fontSize: "1rem", marginTop: 0 }}>Right now</h2>
              <p className="small">Upcoming interviews: {data.upcoming_interviews}</p>
              <p className="small">Outstanding follow-ups: {data.outstanding_follow_ups}</p>
              <p className="small">
                Average time to first response:{" "}
                {data.average_days_to_response === null
                  ? `not enough data (${data.responses_measured} response${data.responses_measured === 1 ? "" : "s"} recorded)`
                  : `${data.average_days_to_response} days`}
              </p>
              <p className="small muted">{data.definitions.average_days_to_response}</p>
            </section>
            <Metric
              title="Response rate"
              rate={data.response_rate}
              definition={data.definitions.response_rate ?? ""}
            />
            <Metric
              title="Interview rate"
              rate={data.interview_rate}
              definition={data.definitions.interview_rate ?? ""}
            />
            <Metric
              title="Offer rate"
              rate={data.offer_rate}
              definition={data.definitions.offer_rate ?? ""}
            />
          </div>
          <section className="card" aria-label="Applications per week">
            <h2 style={{ fontSize: "1rem", marginTop: 0 }}>Applications per week</h2>
            <table className="admin-table">
              <thead>
                <tr>
                  <th scope="col">Week of</th>
                  <th scope="col">Applications</th>
                </tr>
              </thead>
              <tbody>
                {data.over_time.map((w) => (
                  <tr key={String(w.week)}>
                    <td>{String(w.week)}</td>
                    <td>
                      <span
                        aria-hidden
                        style={{
                          display: "inline-block",
                          height: 10,
                          width: `${(Number(w.applications) / max) * 160}px`,
                          background: "currentColor",
                          opacity: 0.4,
                          marginRight: 8,
                        }}
                      />
                      {String(w.applications)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <p className="small muted">{data.definitions.minimum_sample}</p>
        </div>
      )}
    </>
  );
}
