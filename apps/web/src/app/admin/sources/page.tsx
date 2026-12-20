import { AdminNav } from "@/components/admin/AdminNav";
import { Pager } from "@/components/admin/Pager";
import {
  PAGE_SIZE,
  PROVIDER_FAMILIES,
  READINESS_STATES,
  humanize,
  offsetParam,
  readinessQuery,
  type RawParams,
} from "@/lib/admin";
import type { ReadinessPage, ReadinessRow } from "@/lib/admin-types";
import { adminGet } from "@/lib/api/admin-server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Source readiness" };

function Select({
  name,
  label,
  options,
  value,
}: {
  name: string;
  label: string;
  options: readonly string[];
  value: string | null;
}) {
  return (
    <div className="field">
      <label htmlFor={`f-${name}`}>{label}</label>
      <select id={`f-${name}`} name={name} defaultValue={value ?? ""}>
        <option value="">Any</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {humanize(option)}
          </option>
        ))}
      </select>
    </div>
  );
}

function Requirements({ row }: { row: ReadinessRow }) {
  const entries = Object.entries(row.requirements);
  return (
    <dl className="facts">
      {entries.map(([name, requirement]) => (
        <div key={name}>
          <dt>{humanize(name)}</dt>
          <dd>
            <strong data-known={requirement.required}>{humanize(requirement.required)}</strong>
            {" — "}
            {requirement.detail}
          </dd>
        </div>
      ))}
      <div>
        <dt>structured data</dt>
        <dd>
          <strong data-known={row.structured_data_allowed}>
            {humanize(row.structured_data_allowed)}
          </strong>
        </dd>
      </div>
      <div>
        <dt>geography</dt>
        <dd>{row.geography ?? "Unknown (not documented by the provider)"}</dd>
      </div>
      <div>
        <dt>country basis</dt>
        <dd>{row.country_basis}</dd>
      </div>
      <div>
        <dt>rate limits</dt>
        <dd>{row.rate_limits ?? "Not documented"}</dd>
      </div>
      <div>
        <dt>credentials</dt>
        <dd>
          {row.credentials.required.length
            ? `${row.credentials.required.join(", ")}: ${
                row.credentials.configured ? "configured" : "not configured"
              }`
            : "None required"}
        </dd>
      </div>
    </dl>
  );
}

function SourceCard({ row }: { row: ReadinessRow }) {
  return (
    <li className="card admin-source" data-source={row.source_key}>
      <header className="row">
        <h2>
          {row.display_name} <code className="small">{row.source_key}</code>
        </h2>
        <span className="badge" data-state={row.readiness_state}>
          {humanize(row.readiness_state)}
        </span>
      </header>
      <p className="small muted">
        {row.provider_family} · {row.source_kind} · authorization{" "}
        {humanize(row.authorization_status)} · {row.is_enabled ? "enabled" : "disabled"} ·{" "}
        {row.runnable ? "runnable" : "not runnable"}
        {row.synced ? "" : " · not yet synced"} · review: {row.review_reference}
      </p>
      <p className="small">
        Last success: {formatDateTime(row.last_success_at) ?? "never"} · Last failure:{" "}
        {formatDateTime(row.last_failure_at) ?? "never"}
        {row.latest_failure ? ` — ${row.latest_failure}` : ""}
      </p>
      {row.blockers.length ? (
        <>
          <h3>Blockers ({row.blockers.length})</h3>
          <ul className="admin-blockers">
            {row.blockers.map((blocker, index) => (
              <li key={`${blocker.code}-${index}`}>
                <code>{blocker.code}</code> {blocker.detail}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="small">No blockers recorded.</p>
      )}
      <details>
        <summary>Requirements and constraints</summary>
        <Requirements row={row} />
      </details>
    </li>
  );
}

export default async function AdminSourcesPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  const raw = await searchParams;
  const query = readinessQuery(raw);
  const data = await adminGet<ReadinessPage>("sources/readiness", query);
  const offset = offsetParam(raw);
  return (
    <>
      <AdminNav />
      <h1>Source readiness</h1>
      <p className="muted">
        A view only: nothing here approves or enables a source. Approval is a reviewed code change
        (docs/SOURCES.md); facts nobody has verified are shown as unknown.
      </p>
      <form method="get" className="admin-filters" aria-label="Filter sources">
        <Select
          name="state"
          label="Readiness"
          options={READINESS_STATES}
          value={query.get("state")}
        />
        <Select
          name="family"
          label="Provider"
          options={PROVIDER_FAMILIES}
          value={query.get("family")}
        />
        <Select name="kind" label="Kind" options={["live", "fixture"]} value={query.get("kind")} />
        <Select
          name="enabled"
          label="Enabled"
          options={["true", "false"]}
          value={query.get("enabled")}
        />
        <button className="button button--small" type="submit">
          Apply
        </button>
      </form>
      <p className="small" aria-live="polite">
        {data.total} source{data.total === 1 ? "" : "s"}
        {Object.keys(data.by_state).length
          ? ` — ${Object.entries(data.by_state)
              .map(([state, count]) => `${humanize(state)}: ${count}`)
              .join(", ")}`
          : ""}
      </p>
      {data.items.length ? (
        <ul className="list-plain admin-list">
          {data.items.map((row) => (
            <SourceCard key={row.source_key} row={row} />
          ))}
        </ul>
      ) : (
        <p className="card">No sources match these filters.</p>
      )}
      <Pager
        path="/admin/sources"
        query={query}
        offset={offset}
        hasMore={offset + PAGE_SIZE < data.total}
      />
    </>
  );
}
