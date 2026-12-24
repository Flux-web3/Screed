import Link from "next/link";

import type { ApplicationRate } from "@/lib/api/types";
import { StageStrip } from "@/components/StageStrip";
import { Meter, PageHead } from "@/components/ui";
import { rateText } from "@/lib/applications";
import { formatDate } from "@/lib/format";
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
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
      {rate.value === null ? (
        <p>{rateText(rate)}</p>
      ) : (
        <>
          <p className="figure">{rateText(rate)}</p>
          <Meter
            label={title}
            value={rate.numerator}
            max={rate.denominator}
            text={rateText(rate)}
            hideLabel
          />
        </>
      )}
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
      <PageHead
        title="Your application analytics"
        lede="Calculated only from applications you track. Rates stay hidden until there is enough data to mean something."
      />
      <form className="row row--end" aria-label="Date range">
        <div className="field">
          <label htmlFor="a-start">Applied from</label>
          <input id="a-start" name="start" type="date" defaultValue={query.get("start") ?? ""} />
        </div>
        <div className="field">
          <label htmlFor="a-end">Applied to</label>
          <input id="a-end" name="end" type="date" defaultValue={query.get("end") ?? ""} />
        </div>
        <button className="button button--secondary" type="submit">
          Show
        </button>
        {query.size ? <Link href="/applications/analytics">All time</Link> : null}
      </form>

      {data.total === 0 ? (
        <p className="notice analytics-body">
          No applications in this range yet. <Link href="/applications/new">Add one</Link>.
        </p>
      ) : (
        <div className="stack analytics-body">
          <section className="panel" aria-label="Totals">
            <h2>Applications</h2>
            <p className="figure">{data.total}</p>
            <StageStrip byStatus={data.by_status} sentOnly />
            <p className="small muted">{data.definitions.applications}</p>
          </section>
          <div className="grid-2">
            <section className="panel" aria-label="Now">
              <h2>Right now</h2>
              <dl className="counts">
                <div>
                  <dt>Upcoming interviews</dt>
                  <dd>{data.upcoming_interviews}</dd>
                </div>
                <div>
                  <dt>Outstanding follow-ups</dt>
                  <dd>{data.outstanding_follow_ups}</dd>
                </div>
                <div>
                  <dt>Average time to first response</dt>
                  <dd>
                    {data.average_days_to_response === null
                      ? `Not enough data (${data.responses_measured} response${data.responses_measured === 1 ? "" : "s"} recorded)`
                      : `${data.average_days_to_response} days`}
                  </dd>
                </div>
              </dl>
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
          <section className="panel" aria-label="Applications per week">
            <h2>Applications per week</h2>
            <table>
              <thead>
                <tr>
                  <th scope="col">Week of</th>
                  <th scope="col">Applications</th>
                </tr>
              </thead>
              <tbody>
                {data.over_time.map((w) => (
                  <tr key={String(w.week)}>
                    <th scope="row">{formatDate(String(w.week))}</th>
                    <td>
                      <span className="bar-cell">
                        <span
                          aria-hidden="true"
                          style={{ width: `${(Number(w.applications) / max) * 100}%` }}
                        />
                        <span className="num">{String(w.applications)}</span>
                      </span>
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
