import { revalidatePath } from "next/cache";
import Link from "next/link";
import { redirect } from "next/navigation";

import { AdminNav } from "@/components/admin/AdminNav";
import { humanize, type RawParams } from "@/lib/admin";
import type { AbuseSignals, JobReportRow } from "@/lib/admin-types";
import { adminGet, adminPost } from "@/lib/api/admin-server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Reports and limits" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const RESULTS: Record<string, string> = {
  resolved: "Marked as dealt with.",
  dismissed: "Dismissed. The job stays as it is.",
  withdrawn: "The job is taken down, and no import brings it back. Its reports are closed.",
  invalid: "Not applied: choose what to do, and enter your name to take a job down.",
  conflict: "Not applied: someone else has dealt with it.",
};

async function decide(form: FormData): Promise<void> {
  "use server";
  const id = String(form.get("job") ?? "");
  const decision = String(form.get("decision") ?? "");
  const operator = String(form.get("operator") ?? "")
    .trim()
    .slice(0, 120);
  const known = ["resolved", "dismissed", "withdrawn"].includes(decision);
  if (!UUID.test(id) || !known || (decision === "withdrawn" && !operator))
    redirect("/admin/reports?result=invalid");
  let status = 200;
  if (decision === "withdrawn")
    status = await adminPost(`jobs/${id}/withdraw`, { operator, note: "Reported by users" });
  if (status === 200)
    status = await adminPost(`reports/${id}/resolve`, {
      status: decision === "dismissed" ? "dismissed" : "resolved",
    });
  revalidatePath("/admin/reports");
  redirect(`/admin/reports?result=${status === 200 ? decision : "conflict"}`);
}

export default async function AdminReportsPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  const { result } = await searchParams;
  const [reports, signals] = await Promise.all([
    adminGet<JobReportRow[]>("reports"),
    adminGet<AbuseSignals>("abuse"),
  ]);
  const message = typeof result === "string" ? RESULTS[result] : undefined;
  const counts = [
    ["Failed sign-ins", signals.failed_sign_ins],
    ["Registrations", signals.registrations],
  ] as const;
  return (
    <>
      <AdminNav />
      <h1>Reports and limits</h1>
      {message ? (
        <p className="notice" role="status">
          {message}
        </p>
      ) : null}
      <div className="admin-table">
        <table>
          <caption>Jobs that users reported, most reported first</caption>
          <thead>
            <tr>
              {["Job", "Status", "Reports", "Reasons", "Last report", "Decision"].map((cell) => (
                <th key={cell} scope="col">
                  {cell}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {reports.length ? (
              reports.map((row) => (
                <tr key={row.job_id}>
                  <td>
                    <Link href={`/jobs/${row.job_id}`}>{row.title}</Link>
                  </td>
                  <td>{humanize(row.job_status)}</td>
                  <td>{row.reports}</td>
                  <td>{row.reasons.map(humanize).join(", ")}</td>
                  <td>{formatDateTime(row.last_reported_at)}</td>
                  <td>
                    <form action={decide} className="admin-filters">
                      <input type="hidden" name="job" value={row.job_id} />
                      <div className="field">
                        <label htmlFor={`d-${row.job_id}`}>Decision</label>
                        <select id={`d-${row.job_id}`} name="decision" defaultValue="">
                          <option value="">Choose</option>
                          <option value="resolved">Dealt with</option>
                          <option value="dismissed">Dismiss: the job is fine</option>
                          <option value="withdrawn">Take the job down for good</option>
                        </select>
                      </div>
                      <div className="field">
                        <label htmlFor={`o-${row.job_id}`}>Your name</label>
                        <input id={`o-${row.job_id}`} name="operator" maxLength={120} />
                      </div>
                      <button className="button button--small" type="submit">
                        Save
                      </button>
                    </form>
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={6}>No open reports.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="admin-table">
        <table>
          <caption>Sign-ins and registrations (counts only)</caption>
          <thead>
            <tr>
              {["", "Last hour", "Last 24 hours", "Last 7 days"].map((cell) => (
                <th key={cell} scope="col">
                  {cell || <span className="visually-hidden">What</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {counts.map(([name, count]) => (
              <tr key={name}>
                <th scope="row">{name}</th>
                <td>{count.last_hour}</td>
                <td>{count.last_24h}</td>
                <td>{count.last_7d}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="admin-table">
        <table>
          <caption>Request limits in use now</caption>
          <thead>
            <tr>
              {["Limit", "Clients", "Most requests by one"].map((cell) => (
                <th key={cell} scope="col">
                  {cell}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {signals.rate_limit_scopes.length ? (
              signals.rate_limit_scopes.map((row) => (
                <tr key={row.scope}>
                  <th scope="row">{humanize(row.scope)}</th>
                  <td>{row.active_clients}</td>
                  <td>{row.max_count}</td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={3}>None.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
