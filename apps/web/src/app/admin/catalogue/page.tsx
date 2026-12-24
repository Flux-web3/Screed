import { AdminNav } from "@/components/admin/AdminNav";
import {
  CATALOGUE_CATEGORIES,
  CATALOGUE_PERMISSIONS,
  CATALOGUE_STAGES,
  catalogueQuery,
  type RawParams,
} from "@/lib/admin";
import type { CataloguePage, CatalogueRow } from "@/lib/admin-types";
import { adminGet } from "@/lib/api/admin-server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Source catalogue" };

function Filter({
  name,
  label,
  options,
  value,
}: {
  name: string;
  label: string;
  options: Record<string, string>;
  value: string | null;
}) {
  return (
    <div className="field">
      <label htmlFor={`f-${name}`}>{label}</label>
      <select id={`f-${name}`} name={name} defaultValue={value ?? ""}>
        <option value="">Any</option>
        {Object.entries(options).map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </div>
  );
}

function Imports({ row }: { row: CatalogueRow }) {
  if (!row.sources.length) return null;
  return (
    <div className="admin-table">
      <table>
        <caption>Imports kept in the run history</caption>
        <thead>
          <tr>
            {[
              "Source",
              "Enabled",
              "Last success",
              "Last error",
              "Fetched",
              "Inserted",
              "Updated",
              "Rejected",
              "Expired",
            ].map((cell) => (
              <th key={cell} scope="col">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {row.sources.map((source) => (
            <tr key={source.source_key}>
              <td>
                <code>{source.source_key}</code>
              </td>
              <td>{source.is_enabled ? "Yes" : "No"}</td>
              <td>{formatDateTime(source.last_success_at) ?? "Never"}</td>
              <td>{source.last_error_summary ?? "None"}</td>
              <td>{source.fetched}</td>
              <td>{source.inserted}</td>
              <td>{source.updated}</td>
              <td>{source.rejected}</td>
              <td>{source.expired}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Entry({ row }: { row: CatalogueRow }) {
  const facts: [string, string][] = [
    ["Coverage", row.coverage],
    ["Access", row.access],
    ["Cost", row.cost],
    ["Authentication", row.authentication],
    ["Attribution", row.attribution],
    ["Application link", row.apply_link],
    ["Retention", row.retention],
    ["Without automated access", row.alternative],
    ["Reviewed", row.reviewed_on],
  ];
  return (
    <li className="card admin-source" data-source={row.key}>
      <header className="row">
        <h2>
          <a href={row.url} target="_blank" rel="noopener noreferrer nofollow">
            {row.name}
          </a>
        </h2>
        <span className="badge">
          {row.stage}. {row.stage_label}
        </span>
      </header>
      <p className="small">
        <strong>{CATALOGUE_PERMISSIONS[row.permission] ?? row.permission}.</strong> {row.finding}
        {row.evidence ? (
          <>
            {" "}
            <a href={row.evidence} target="_blank" rel="noopener noreferrer nofollow">
              Terms
              <span className="visually-hidden"> of {row.name}</span>
            </a>
          </>
        ) : null}
      </p>
      <Imports row={row} />
      <details>
        <summary>Details</summary>
        <dl className="facts">
          {facts.map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </details>
    </li>
  );
}

export default async function AdminCataloguePage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  const query = catalogueQuery(await searchParams);
  const data = await adminGet<CataloguePage>("sources/catalogue", query);
  return (
    <>
      <AdminNav />
      <h1>Source catalogue</h1>
      <p className="muted">
        Every source researched so far, including those SCREED may not use. Changes are made in code
        after a terms review.
      </p>
      <form method="get" className="admin-filters" aria-label="Filter the catalogue">
        <Filter
          name="category"
          label="Category"
          options={CATALOGUE_CATEGORIES}
          value={query.get("category")}
        />
        <Filter
          name="permission"
          label="Permission"
          options={CATALOGUE_PERMISSIONS}
          value={query.get("permission")}
        />
        <Filter name="stage" label="Status" options={CATALOGUE_STAGES} value={query.get("stage")} />
        <button className="button button--small" type="submit">
          Apply
        </button>
      </form>
      <p className="small" aria-live="polite">
        {data.total} source{data.total === 1 ? "" : "s"}
      </p>
      {data.items.length ? (
        <ul className="list-plain admin-list">
          {data.items.map((row) => (
            <Entry key={row.key} row={row} />
          ))}
        </ul>
      ) : (
        <p className="card">No sources match these filters.</p>
      )}
    </>
  );
}
