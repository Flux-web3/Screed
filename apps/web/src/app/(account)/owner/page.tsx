import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { BarChart } from "@/components/BarChart";
import { PageHead } from "@/components/ui";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import type { OwnerDashboard } from "@/lib/api/types";
import { formatDate } from "@/lib/format";
import { requireAccount } from "@/lib/guard";
import { MOST_DAILY_BARS, PERIODS, comparison, ownerQuery, toBars } from "@/lib/owner";
import type { RawParams } from "@/lib/search";

export const metadata = { title: "Owner’s dashboard" };

function Figure({ title, value, children }: { title: string; value: number; children: ReactNode }) {
  return (
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
      <p className="figure">{value}</p>
      <p className="small muted">{children}</p>
    </section>
  );
}

function Ranking({
  title,
  head,
  rows,
}: {
  title: string;
  head: string;
  rows: { key: string; name: ReactNode; clicks: number; visitors: number }[];
}) {
  const most = Math.max(1, ...rows.map((row) => row.clicks));
  return (
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
      <table className="ranking">
        <thead>
          <tr>
            <th scope="col">{head}</th>
            <th scope="col">Presses</th>
            <th scope="col">Visitors</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row">
                {row.name}
                <span
                  className="ranking__bar"
                  aria-hidden="true"
                  style={{ width: `${(row.clicks / most) * 100}%` }}
                />
              </th>
              <td className="num">{row.clicks}</td>
              <td className="num">{row.visitors}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** The API decides who may see this, from a role stored for the account. */
export default async function OwnerPage({ searchParams }: { searchParams: Promise<RawParams> }) {
  await requireAccount("/owner", searchParams);
  const query = ownerQuery(await searchParams);
  let data: OwnerDashboard | null = null;
  let problem: string | null = null;
  try {
    data = await me.ownerDashboard(query);
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 404) notFound();
    if (!(caught instanceof ApiError && caught.status === 422)) throw caught;
    problem = caught.message;
  }
  const chosen = query.has("first_day");
  return (
    <>
      <PageHead
        title="Owner’s dashboard"
        lede="Accounts and application links, for all of SCREED."
        actions={
          <Link className="button button--secondary" href="/owner/contacts">
            Support contacts
          </Link>
        }
      />
      <div className="stack">
        <nav className="row periods" aria-label="Period">
          {PERIODS.map((period) => (
            <Link
              key={period.days}
              className="button button--secondary button--small"
              href={`/owner?days=${period.days}`}
              aria-current={query.get("days") === period.days ? "page" : undefined}
            >
              {period.label}
            </Link>
          ))}
        </nav>
        <details className="period-form" open={chosen}>
          <summary>Choose dates</summary>
          <form className="row row--end" action="/owner">
            <div className="field">
              <label htmlFor="o-from">First day</label>
              <input
                id="o-from"
                name="from"
                type="date"
                required
                defaultValue={query.get("first_day") ?? ""}
              />
            </div>
            <div className="field">
              <label htmlFor="o-to">Last day</label>
              <input
                id="o-to"
                name="to"
                type="date"
                required
                defaultValue={query.get("last_day") ?? ""}
              />
            </div>
            <button className="button" type="submit">
              Show
            </button>
          </form>
        </details>
        {problem ? (
          <p className="notice notice--error" role="alert">
            {problem}.
          </p>
        ) : null}
        {data ? <Numbers data={data} /> : null}
      </div>
    </>
  );
}

function Numbers({ data }: { data: OwnerDashboard }) {
  const { users, clicks, days } = data;
  const each = days.length > MOST_DAILY_BARS ? "week" : "day";
  const pressed = clicks.total > 0;
  return (
    <>
      <p className="small muted">
        {data.first_day === data.last_day
          ? formatDate(data.first_day)
          : `${formatDate(data.first_day)} to ${formatDate(data.last_day)}`}
        , in {data.time_zone} time
        {data.last_day === data.today ? ", up to now" : ""}.
      </p>
      <div className="figures">
        <Figure title="Accounts" value={users.total}>
          {users.total_before} at the start of the period
        </Figure>
        <Figure title="New accounts" value={users.registered}>
          {comparison(users.registered, users.registered_previous, days.length)}
        </Figure>
        <Figure title="Link presses" value={clicks.total}>
          {comparison(clicks.total, clicks.total_previous, days.length)}
        </Figure>
        <Figure title="Visitors who pressed" value={clicks.visitors}>
          On {clicks.jobs} {clicks.jobs === 1 ? "job" : "different jobs"}
        </Figure>
      </div>
      {days.length > 1 && users.registered > 0 ? (
        <section className="panel" aria-label={`New accounts per ${each}`}>
          <h2>New accounts per {each}</h2>
          <BarChart
            bars={toBars(days, "registered")}
            name={`New accounts per ${each}`}
            unit="new accounts"
          />
        </section>
      ) : null}
      {pressed ? (
        <>
          {days.length > 1 ? (
            <section className="panel" aria-label={`Link presses per ${each}`}>
              <h2>Link presses per {each}</h2>
              <BarChart
                bars={toBars(days, "clicks")}
                name={`Link presses per ${each}`}
                unit="link presses"
              />
            </section>
          ) : null}
          <Ranking
            title="By source"
            head="Source"
            rows={clicks.by_source.map((s) => ({ ...s, key: s.source_key }))}
          />
          <Ranking
            title={
              clicks.jobs > clicks.by_job.length ? `Top ${clicks.by_job.length} jobs` : "By job"
            }
            head="Job"
            rows={clicks.by_job.map((j) => ({
              key: j.job_id,
              clicks: j.clicks,
              visitors: j.visitors,
              name: (
                <>
                  <Link href={`/jobs/${j.job_id}`}>{j.title}</Link>
                  {j.company ? <span className="small muted"> {j.company}</span> : null}
                </>
              ),
            }))}
          />
        </>
      ) : (
        <p className="notice">
          {clicks.counted_since
            ? "Nobody pressed an application link in this period."
            : "No press on an application link has been counted yet. Counting starts with the first one; there are no figures from before."}
        </p>
      )}
      {days.length > 1 ? (
        <details className="panel">
          <summary>Every day in numbers</summary>
          <table>
            <thead>
              <tr>
                <th scope="col">Day</th>
                <th scope="col">New accounts</th>
                <th scope="col">Presses</th>
                <th scope="col">Visitors</th>
              </tr>
            </thead>
            <tbody>
              {[...days].reverse().map((day) => (
                <tr key={day.day}>
                  <th scope="row">{formatDate(day.day)}</th>
                  <td className="num">{day.registered}</td>
                  <td className="num">{day.clicks}</td>
                  <td className="num">{day.visitors}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      ) : null}
      <details className="panel">
        <summary>How this is counted</summary>
        <ul>
          <li>
            {clicks.counted_since
              ? `Link presses are counted since ${formatDate(clicks.counted_since)}. Nothing is estimated for the time before.`
              : "Nothing is estimated for the time before the first press."}
          </li>
          <li>
            A press is counted when someone opens a job’s original advert from its page on SCREED,
            on the website or in Telegram. It does not mean that they applied. Links opened directly
            from a message of the bot are not counted.
          </li>
          <li>Pressing the same link again within 10 seconds counts once.</li>
          <li>
            Visitors are counted afresh each day, so that nobody can be followed from day to day.
            Someone who comes on three days counts three times.
          </li>
          <li>
            Accounts are the ones that exist now. A deleted account disappears from past days too.
          </li>
        </ul>
      </details>
    </>
  );
}
