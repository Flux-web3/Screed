import Link from "next/link";

import { Meter, PageHead, Panel, Tick } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { STATUS_ICONS, STATUS_LABELS, percent } from "@/lib/profile";

export const metadata = { title: "Career insights" };

export default async function InsightsPage() {
  await requireLinkedAccount("/profile/insights");
  const gaps = await me.skillGaps();
  return (
    <div className="stack narrow">
      <PageHead
        title="Career insights"
        lede="What employers are asking for in the roles you want, and what your profile already shows."
      />
      <Panel title="Skills in demand for your target roles" id="gaps-title">
        {gaps.skills.length ? (
          <Meter
            label="In-demand skills you have confirmed"
            value={gaps.skills.filter((s) => s.status === "confirmed").length}
            max={gaps.skills.length}
            half={gaps.skills.filter((s) => s.status === "unconfirmed").length}
            text={`${gaps.skills.filter((s) => s.status === "confirmed").length} of ${gaps.skills.length}`}
          />
        ) : null}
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
              <div className="table-wrap" role="region" aria-label="Skills in demand" tabIndex={0}>
                <table>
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
                        <th scope="row">{s.skill}</th>
                        <td>
                          <span className="bar-cell">
                            <span style={{ width: `${s.share * 100}%` }} aria-hidden="true" />
                            <span className="num">
                              {s.jobs} ({percent(s.share)})
                            </span>
                          </span>
                        </td>
                        <td>
                          <span className="with-tick">
                            <Tick status={s.status}>{STATUS_ICONS[s.status]}</Tick>
                            {STATUS_LABELS[s.status]}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
        <p className="small muted">{gaps.note}</p>
      </Panel>
      <p className="small muted">
        Each job page also shows how your profile lines up with that job’s listed skills and
        requirements.
      </p>
    </div>
  );
}
