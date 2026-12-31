import Link from "next/link";

import { AdminNav } from "@/components/admin/AdminNav";
import { Pager } from "@/components/admin/Pager";
import {
  PAGE_SIZE,
  RUN_STATUSES,
  humanize,
  offsetParam,
  runsQuery,
  tookText,
  type RawParams,
} from "@/lib/admin";
import type { RunRow } from "@/lib/admin-types";
import { adminGet } from "@/lib/api/admin-server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Runs" };

export default async function AdminRunsPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  const raw = await searchParams;
  const query = runsQuery(raw);
  const fetched = await adminGet<RunRow[]>("runs", query);
  const runs = fetched.slice(0, PAGE_SIZE);
  const offset = offsetParam(raw);
  return (
    <>
      <AdminNav />
      <h1>Recent source runs</h1>
      <form method="get" className="admin-filters" aria-label="Filter runs">
        <div className="field">
          <label htmlFor="f-status">Status</label>
          <select id="f-status" name="status" defaultValue={query.get("status") ?? ""}>
            <option value="">Any</option>
            {RUN_STATUSES.map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="f-source">Source key</label>
          <input id="f-source" name="source_key" defaultValue={query.get("source_key") ?? ""} />
        </div>
        <button className="button button--small" type="submit">
          Apply
        </button>
      </form>
      <div className="admin-table">
        <table>
          <caption>Runs, newest first</caption>
          <thead>
            <tr>
              {[
                "Started",
                "Took",
                "Source",
                "Status",
                "Trigger",
                "Fetched",
                "Accepted",
                "Rejected",
                "Inserted",
                "Duplicates",
                "Error",
              ].map((cell) => (
                <th key={cell} scope="col">
                  {cell}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {runs.length ? (
              runs.map((run) => (
                <tr key={run.id} data-status={run.status}>
                  <td>{formatDateTime(run.started_at)}</td>
                  <td>{tookText(run.started_at, run.finished_at)}</td>
                  <td>
                    <Link href={`/admin/runs?source_key=${encodeURIComponent(run.source_key)}`}>
                      {run.source_key}
                    </Link>
                  </td>
                  <td>{run.status}</td>
                  <td>{run.trigger}</td>
                  <td>{run.fetched_count}</td>
                  <td>{run.accepted_count}</td>
                  <td>{run.rejected_count}</td>
                  <td>{run.inserted_count}</td>
                  <td>{run.duplicate_count}</td>
                  <td>
                    {run.error_code
                      ? `${humanize(run.error_code)}: ${run.error_summary ?? ""}`
                      : "—"}
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={11}>No runs match these filters.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager
        path="/admin/runs"
        query={query}
        offset={offset}
        hasMore={fetched.length > PAGE_SIZE}
      />
    </>
  );
}
