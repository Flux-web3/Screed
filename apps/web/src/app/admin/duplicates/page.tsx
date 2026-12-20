import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { AdminNav } from "@/components/admin/AdminNav";
import { humanize, type RawParams } from "@/lib/admin";
import type { DuplicateCandidate, DuplicateJob, DuplicatePage } from "@/lib/admin-types";
import { adminGet, adminPost } from "@/lib/api/admin-server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Duplicates" };

const STATUSES = ["pending", "merged", "distinct", "superseded"] as const;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

async function decide(form: FormData): Promise<void> {
  "use server";
  const id = String(form.get("candidate") ?? "");
  const decision = String(form.get("decision") ?? "");
  const canonical = String(form.get("canonical") ?? "");
  const operator = String(form.get("operator") ?? "")
    .trim()
    .slice(0, 120);
  const note = String(form.get("note") ?? "")
    .trim()
    .slice(0, 500);
  if (!UUID.test(id) || !["merge", "distinct"].includes(decision) || !operator) {
    redirect("/admin/duplicates?result=invalid");
  }
  if (decision === "merge" && !UUID.test(canonical)) redirect("/admin/duplicates?result=invalid");
  const status = await adminPost(`duplicates/${id}/decision`, {
    decision,
    operator,
    note: note || null,
    canonical_job_id: decision === "merge" ? canonical : null,
  });
  revalidatePath("/admin/duplicates");
  redirect(`/admin/duplicates?result=${status === 200 ? decision : "conflict"}`);
}

const RESULTS: Record<string, string> = {
  merge: "Merged: the duplicate is closed and its listings now belong to the canonical job.",
  distinct: "Marked distinct: this pair will not be suggested again.",
  conflict: "Not applied: the pair was already decided, or a job changed meanwhile.",
  invalid: "Not applied: choose a decision and enter your name.",
};

function JobCell({ job }: { job: DuplicateJob | null }) {
  if (!job) return <span>Job removed</span>;
  return (
    <div>
      <strong>{job.title}</strong>
      <div>{job.company_name ?? "Unknown company"}</div>
      <div>
        {[job.city, job.country_code, job.work_mode && humanize(job.work_mode)]
          .filter(Boolean)
          .join(" · ") || "Location not stated"}
      </div>
      <div>
        Sources: {job.sources.join(", ") || "none"}
        {job.is_synthetic ? " (synthetic)" : ""}
      </div>
      <div>
        Quality {job.quality_score ?? "n/a"} · first seen {formatDateTime(job.first_seen_at)}
      </div>
    </div>
  );
}

function DecisionForm({ item }: { item: DuplicateCandidate }) {
  const suggested = item.evidence.suggested_canonical_job_id ?? item.job_a?.id;
  return (
    <form action={decide} className="admin-filters" aria-label="Decide this pair">
      <input type="hidden" name="candidate" value={item.id} />
      <div className="field">
        <label htmlFor={`c-${item.id}`}>Keep (canonical)</label>
        <select id={`c-${item.id}`} name="canonical" defaultValue={suggested}>
          {[item.job_a, item.job_b].map((job) =>
            job ? (
              <option key={job.id} value={job.id}>
                {job.sources.join(", ") || job.id.slice(0, 8)}
                {job.id === suggested ? " (suggested)" : ""}
              </option>
            ) : null,
          )}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`o-${item.id}`}>Your name</label>
        <input id={`o-${item.id}`} name="operator" required maxLength={120} />
      </div>
      <div className="field">
        <label htmlFor={`n-${item.id}`}>Note</label>
        <input id={`n-${item.id}`} name="note" maxLength={500} />
      </div>
      <button className="button button--small" type="submit" name="decision" value="merge">
        Merge
      </button>
      <button
        className="button button--secondary button--small"
        type="submit"
        name="decision"
        value="distinct"
      >
        Distinct
      </button>
    </form>
  );
}

export default async function AdminDuplicatesPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  const raw = await searchParams;
  const requested = typeof raw.status === "string" ? raw.status : "pending";
  const status = (STATUSES as readonly string[]).includes(requested) ? requested : "pending";
  const result = typeof raw.result === "string" ? RESULTS[raw.result] : undefined;
  const page = await adminGet<DuplicatePage>("duplicates", new URLSearchParams({ status }));
  return (
    <>
      <AdminNav />
      <h1>Suspected duplicates</h1>
      <p>
        Pairs of open jobs from different providers at the same company with the same normalized
        title and no conflicting facts. Nothing is merged without a decision here.{" "}
        {page.pending_total} pending.
      </p>
      {result ? (
        <p className="notice" role="status">
          {result}
        </p>
      ) : null}
      <form method="get" className="admin-filters" aria-label="Filter pairs">
        <div className="field">
          <label htmlFor="f-status">Status</label>
          <select id="f-status" name="status" defaultValue={status}>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        <button className="button button--small" type="submit">
          Apply
        </button>
      </form>
      <div className="admin-table">
        <table>
          <caption>Pairs, highest confidence first</caption>
          <thead>
            <tr>
              {[
                "Confidence",
                "Evidence",
                "Job A",
                "Job B",
                status === "pending" ? "Decision" : "Outcome",
              ].map((cell) => (
                <th key={cell} scope="col">
                  {cell}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {page.items.length ? (
              page.items.map((item) => (
                <tr key={item.id} data-testid="duplicate-pair">
                  <td>{item.confidence}</td>
                  <td>
                    <ul>
                      {item.evidence.signals.map((signal) => (
                        <li key={signal}>{humanize(signal)}</li>
                      ))}
                      {item.evidence.description_similarity !== undefined ? (
                        <li>
                          Description similarity{" "}
                          {Math.round(item.evidence.description_similarity * 100)}%
                        </li>
                      ) : null}
                    </ul>
                  </td>
                  <td>
                    <JobCell job={item.job_a} />
                  </td>
                  <td>
                    <JobCell job={item.job_b} />
                  </td>
                  <td>
                    {item.status === "pending" ? (
                      <DecisionForm item={item} />
                    ) : (
                      <span>
                        {humanize(item.status)} by {item.decided_by ?? "unknown"}{" "}
                        {formatDateTime(item.decided_at)}
                        {item.decision_note ? ` — ${item.decision_note}` : ""}
                      </span>
                    )}
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={5}>No {status} pairs.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
