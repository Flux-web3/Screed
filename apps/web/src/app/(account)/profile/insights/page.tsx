import Link from "next/link";

import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { STATUS_ICONS, STATUS_LABELS, percent } from "@/lib/profile";

export const metadata = { title: "Career insights" };

export default async function InsightsPage() {
  await requireLinkedAccount("/profile/insights");
  const gaps = await me.skillGaps();
  return (
    <div className="stack">
      <section className="card stack" aria-labelledby="gaps-title">
        <h2 id="gaps-title" style={{ fontSize: "1.1rem", margin: 0 }}>
          Skills in demand for your target roles
        </h2>
        {gaps.basis === "none" ? (
          <p>
            Add target job titles in <Link href="/preferences">your preferences</Link> (or a role in
            your <Link href="/profile/experience">experience</Link>) to see which skills open jobs
            ask for.
          </p>
        ) : (
          <>
            <p className="small">
              Based on {gaps.jobs_considered} open job(s) with titles like{" "}
              <strong>{gaps.target_titles.join(", ")}</strong>
              {gaps.basis === "latest_role"
                ? " (your latest role; set target titles to change this)"
                : ""}
              .
            </p>
            {gaps.insufficient_market_data ? (
              <p className="notice notice--warning small" role="status">
                Not enough matching jobs for reliable figures. Treat these as examples, not trends.
              </p>
            ) : null}
            {gaps.skills.length === 0 ? (
              <p className="muted small">These jobs do not list specific skills.</p>
            ) : (
              <table className="admin-table small">
                <thead>
                  <tr>
                    <th scope="col">Skill</th>
                    <th scope="col">Jobs asking</th>
                    <th scope="col">Your profile</th>
                  </tr>
                </thead>
                <tbody>
                  {gaps.skills.map((s) => (
                    <tr key={s.skill}>
                      <td>{s.skill}</td>
                      <td>
                        {s.jobs} ({percent(s.share)})
                      </td>
                      <td>
                        <span aria-hidden="true">{STATUS_ICONS[s.status]}</span>{" "}
                        {STATUS_LABELS[s.status]}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </>
        )}
        <p className="small muted">{gaps.note}</p>
      </section>
      <p className="small">
        Each job page also shows how your profile lines up with that job’s listed skills and
        requirements.
      </p>
    </div>
  );
}
