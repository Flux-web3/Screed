import Link from "next/link";

import type { ApplicationAnalytics, ApplicationRate } from "@/lib/api/types";
import { StageStrip } from "@/components/StageStrip";
import { Meter, PageHead } from "@/components/ui";
import { SUBMISSION_CHANNELS, days, rateText, statusLabel } from "@/lib/applications";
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

type Group = ApplicationAnalytics["by_source"][number];

/** A share in a table: the percentage, or the bare count where one would mislead. */
function share(rate: ApplicationRate): string {
  const count = `${rate.numerator} of ${rate.denominator}`;
  return rate.value === null ? count : `${rateText(rate)} (${count})`;
}

function Groups({
  title,
  column,
  groups,
  name,
  note,
}: {
  title: string;
  column: string;
  groups: Group[];
  name: (group: Group) => string;
  note?: string;
}) {
  return (
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
      <table className="table--stack">
        <thead>
          <tr>
            <th scope="col">{column}</th>
            <th scope="col">Sent</th>
            <th scope="col">Answered</th>
            <th scope="col">Interview</th>
            <th scope="col">Offer</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((group) => (
            <tr key={group.name ?? ""}>
              <td>
                <strong>{name(group)}</strong>
              </td>
              <td data-label="Sent">{group.total}</td>
              <td data-label="Answered">{share(group.response_rate)}</td>
              <td data-label="Interview">{share(group.interview_rate)}</td>
              <td data-label="Offer">{share(group.offer_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {note ? <p className="small muted">{note}</p> : null}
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
  const stages = data.time_in_stage.filter((s) => s.measured + s.there_now > 0);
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
                      : days(data.average_days_to_response)}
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
            <section className="panel" aria-label="Follow-ups">
              <h2>Answered after a follow-up</h2>
              <p className={data.follow_ups.answered.value === null ? undefined : "figure"}>
                {rateText(data.follow_ups.answered)}
              </p>
              <p className="small muted">
                {data.follow_ups.applications === 0
                  ? "No follow-ups sent before an answer yet. "
                  : `${data.follow_ups.answered.numerator} of ${data.follow_ups.answered.denominator}. `}
                {data.definitions.follow_ups}
              </p>
            </section>
          </div>
          <section className="panel" aria-label="Time in each stage">
            <h2>Time in each stage</h2>
            <table className="table--stack">
              <thead>
                <tr>
                  <th scope="col">Stage</th>
                  <th scope="col">Typical time</th>
                  <th scope="col">There now</th>
                </tr>
              </thead>
              <tbody>
                {stages.map((s) => (
                  <tr key={s.stage}>
                    <td>
                      <strong>{statusLabel(s.stage)}</strong>
                    </td>
                    <td data-label="Typical time">
                      {s.median_days === null
                        ? `Not enough data (${s.measured} finished)`
                        : `${days(s.median_days)} (${s.measured} finished)`}
                    </td>
                    <td data-label="There now">
                      {s.there_now === 0
                        ? "None"
                        : s.longest_now_days === null
                          ? s.there_now
                          : `${s.there_now}, longest ${days(s.longest_now_days)}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small muted">{data.definitions.time_in_stage}</p>
          </section>
          <Groups
            title="By source"
            column="Where you found it"
            groups={data.by_source}
            name={(g) => g.name ?? "Not stated"}
            note={
              data.other_sources
                ? `${data.other_sources} more from smaller sources. ${data.definitions.breakdown}`
                : data.definitions.breakdown
            }
          />
          <Groups
            title="By how you applied"
            column="How you applied"
            groups={data.by_channel}
            name={(g) => (g.name ? (SUBMISSION_CHANNELS[g.name] ?? g.name) : "Not stated")}
          />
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
