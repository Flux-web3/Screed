import { AdminNav } from "@/components/admin/AdminNav";
import { coverageQuery, humanize, percent, qualityQuery, type RawParams } from "@/lib/admin";
import {
  MARKET_SEGMENTS,
  type CoverageReport,
  type Distribution,
  type QualityReport,
} from "@/lib/admin-types";
import { adminGet } from "@/lib/api/admin-server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Coverage" };

const COMPLETENESS = [
  "missing_country",
  "missing_location",
  "missing_salary",
  "missing_published_at",
  "missing_work_mode",
  "missing_employment_type",
  "missing_job_function",
] as const;

function Table({
  caption,
  head,
  rows,
}: {
  caption: string;
  head: string[];
  rows: (string | number)[][];
}) {
  return (
    <div className="admin-table">
      <table>
        <caption>{caption}</caption>
        <thead>
          <tr>
            {head.map((cell) => (
              <th key={cell} scope="col">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length ? (
            rows.map((row, index) => (
              <tr key={index}>
                {row.map((cell, cellIndex) => (
                  <td key={cellIndex}>{cell}</td>
                ))}
              </tr>
            ))
          ) : (
            <tr>
              <td colSpan={head.length}>None recorded.</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function DistributionTable({ name, data }: { name: string; data: Distribution }) {
  return (
    <Table
      caption={`${humanize(name)} (jobs)`}
      head={["Value", "Jobs", "Declared by source", "Rule-derived", "No provenance"]}
      rows={[
        ...data.values.map((v) => [
          humanize(v.value),
          v.jobs,
          v.source_declared,
          v.rule_derived,
          v.no_provenance,
        ]),
        ["unknown", data.unknown_jobs, "—", "—", "—"],
      ]}
    />
  );
}

function Coverage({ report }: { report: CoverageReport }) {
  const excluded = report.scope.excluded_listings;
  const exclusions = (
    <p className="small muted">
      Excluded from these figures: {excluded.fixture_source_listings} fixture-source listing(s),{" "}
      {excluded.synthetic_job_listings} synthetic-job listing(s).
    </p>
  );
  if (!report.measurable || !report.totals) {
    return (
      <section className="notice notice--warning" data-testid="coverage-not-measurable">
        <h2>Coverage is not yet measurable</h2>
        <p>{report.reason}</p>
        {exclusions}
      </section>
    );
  }
  const t = report.totals;
  return (
    <section data-testid="coverage-report">
      <h2>Coverage of real listings</h2>
      {exclusions}
      {report.warnings?.length ? (
        <ul className="notice notice--warning">
          {report.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      ) : null}
      <dl className="facts">
        <div>
          <dt>Jobs (distinct)</dt>
          <dd>{t.jobs}</dd>
        </div>
        <div>
          <dt>Listings</dt>
          <dd>{t.listings}</dd>
        </div>
        <div>
          <dt>Jobs with more than one listing</dt>
          <dd>{t.jobs_with_multiple_listings}</dd>
        </div>
        <div>
          <dt>Sources with listings</dt>
          <dd>{t.sources}</dd>
        </div>
        <div>
          <dt>Jobs with a known country</dt>
          <dd>{percent(report.countries?.known_country_jobs_share)}</dd>
        </div>
      </dl>
      {report.markets ? (
        <Table
          caption="Market segments (live jobs; global remote = remote with no stated country)"
          head={["Segment", "Jobs", "Share"]}
          rows={MARKET_SEGMENTS.map((name) => [
            humanize(name),
            report.markets![name].count,
            percent(report.markets![name].share),
          ])}
        />
      ) : null}
      {report.markets?.gaps.length ? (
        <ul className="notice notice--warning" aria-label="Coverage gaps">
          {report.markets.gaps.map((gap) => (
            <li key={gap}>{gap}</li>
          ))}
        </ul>
      ) : null}
      <Table
        caption="By source"
        head={["Source", "Listings", "Jobs", "Last success"]}
        rows={(report.by_source ?? []).map((s) => [
          s.source_key,
          s.listings,
          s.jobs,
          formatDateTime(s.last_success_at) ?? "never",
        ])}
      />
      <Table
        caption="Countries (explicit ISO codes from the source only)"
        head={["Country", "Jobs", "Listings"]}
        rows={[
          ...(report.countries?.known ?? []).map((c) => [c.country, c.jobs, c.listings]),
          ["Unknown", report.countries?.unknown.jobs ?? 0, report.countries?.unknown.listings ?? 0],
        ]}
      />
      <Table
        caption="Country by source (listings)"
        head={["Source", "Country", "Listings"]}
        rows={(report.country_by_source ?? []).map((r) => [
          r.source_key,
          r.country ?? "Unknown",
          r.listings,
        ])}
      />
      {report.distributions
        ? Object.entries(report.distributions).map(([name, data]) => (
            <DistributionTable key={name} name={name} data={data} />
          ))
        : null}
      {report.freshness ? (
        <>
          <Table
            caption="Publication date (jobs)"
            head={["Bucket", "Jobs"]}
            rows={Object.entries(report.freshness.published_at_jobs).map(([k, v]) => [
              humanize(k),
              v,
            ])}
          />
          <Table
            caption="Last seen at the source (listings)"
            head={["Bucket", "Listings"]}
            rows={Object.entries(report.freshness.last_seen_listings).map(([k, v]) => [
              humanize(k),
              v,
            ])}
          />
        </>
      ) : null}
      <Table
        caption="Completeness by source (listings missing each field)"
        head={[
          "Source",
          "Listings",
          ...COMPLETENESS.map((c) => humanize(c.replace("missing_", ""))),
        ]}
        rows={(report.completeness ?? []).map((row) => [
          row.source_key,
          row.listings,
          ...COMPLETENESS.map((name) => {
            const cell = row[name] as { count: number; share: number | null };
            return `${cell.count} (${percent(cell.share)})`;
          }),
        ])}
      />
    </section>
  );
}

function Quality({ report }: { report: QualityReport }) {
  return (
    <section data-testid="quality-report">
      <h2>Ingestion quality, last {report.window_days} days</h2>
      <Table
        caption="Runs by source"
        head={[
          "Source",
          "Runs",
          "Succeeded",
          "Partial",
          "Failed",
          "Fetched",
          "Accepted",
          "Rejected",
          "Duplicates",
          "Merged",
          "Last success",
          "Last failure",
        ]}
        rows={report.sources.map((s) => [
          s.synthetic ? `${s.source_key} (synthetic)` : s.source_key,
          s.runs,
          s.succeeded,
          s.partial,
          s.failed,
          s.fetched,
          s.accepted,
          s.rejected,
          s.duplicates_in_run,
          s.merged_across_sources,
          formatDateTime(s.last_success_at) ?? "never",
          formatDateTime(s.last_failure_at) ?? "never",
        ])}
      />
      <Table
        caption="Recorded rejections by reason (a bounded sample per run when marked incomplete)"
        head={["Source", "Reason", "Recorded", "Complete?"]}
        rows={report.sources.flatMap((s) =>
          Object.entries(s.rejections_by_reason).map(([reason, count]) => [
            s.source_key,
            humanize(reason),
            count,
            s.rejection_reasons_complete ? "yes" : `sample of ${s.rejected}`,
          ]),
        )}
      />
    </section>
  );
}

export default async function AdminCoveragePage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  const raw = await searchParams;
  const cq = coverageQuery(raw);
  const qq = qualityQuery(raw);
  const [coverage, quality] = await Promise.all([
    adminGet<CoverageReport>("coverage", cq),
    adminGet<QualityReport>("coverage/quality", qq),
  ]);
  return (
    <>
      <AdminNav />
      <h1>Coverage</h1>
      <p className="muted">
        Counts from stored listings of live sources only. Fixture and synthetic records are
        excluded. Unknown geography is never counted as a country, and there is no composite score:
        the underlying counts are shown as they are.
      </p>
      <form method="get" className="admin-filters" aria-label="Filter coverage">
        <div className="field">
          <label htmlFor="f-source">Source key</label>
          <input id="f-source" name="source_key" defaultValue={cq.get("source_key") ?? ""} />
        </div>
        <div className="field">
          <label htmlFor="f-days">Run window (days)</label>
          <input
            id="f-days"
            name="days"
            type="number"
            min={1}
            max={365}
            defaultValue={qq.get("days") ?? "30"}
          />
        </div>
        <div className="checks">
          <label>
            <input
              type="checkbox"
              name="include_closed"
              value="true"
              defaultChecked={cq.has("include_closed")}
            />{" "}
            Include closed and missing listings
          </label>
          <label>
            <input
              type="checkbox"
              name="include_synthetic"
              value="true"
              defaultChecked={qq.has("include_synthetic")}
            />{" "}
            Show fixture sources in run quality
          </label>
        </div>
        <button className="button button--small" type="submit">
          Apply
        </button>
      </form>
      <p className="small muted">Generated {formatDateTime(coverage.generated_at)}</p>
      <Coverage report={coverage} />
      <Quality report={quality} />
    </>
  );
}
