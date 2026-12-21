import Link from "next/link";

import { ProfileIntroForm } from "@/components/ProfileIntroForm";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Profile" };

export default async function ProfilePage() {
  await requireLinkedAccount("/profile");
  const [overview, profile] = await Promise.all([me.profileOverview(), me.profile()]);
  const c = overview.completeness as unknown as import("@/lib/profile").Completeness;
  return (
    <div className="stack">
      <section className="card stack" aria-labelledby="completeness-title">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 id="completeness-title" style={{ margin: 0 }}>
            Profile completeness
          </h2>
          <strong aria-label={`${c.score} out of 100`}>{c.score}/100</strong>
        </div>
        <progress max={100} value={c.score} aria-hidden="true" style={{ width: "100%" }} />
        <p className="small muted">{c.explanation}</p>
        {overview.resumes_pending_review ? (
          <p className="notice notice--warning">
            {c.pending_review_items} extracted item(s) are waiting for your review.{" "}
            <Link href="/profile/resume">Review them</Link>
          </p>
        ) : null}
        <ul className="list-plain stack" style={{ gap: 4 }} aria-label="Sections">
          {c.sections.map((s) => (
            <li key={s.key} className="small">
              <span aria-hidden="true">{s.done ? "✓" : "○"}</span>{" "}
              <span className="visually-hidden">{s.done ? "Done:" : "To do:"}</span>
              <Link href={s.action}>{s.label}</Link>{" "}
              <span className="muted">
                ({s.weight}) — {s.detail}
              </span>
            </li>
          ))}
        </ul>
        <p className="small muted">
          {c.evidenced_skills} skill(s) backed by your experience · {c.unconfirmed_skills} not
          confirmed
        </p>
      </section>
      <section aria-labelledby="intro-title" className="stack">
        <h2 id="intro-title" style={{ fontSize: "1.1rem", margin: 0 }}>
          Headline and summary
        </h2>
        <ProfileIntroForm profile={profile} />
      </section>
      <p className="small">
        Version {overview.profile_version} · {overview.counts.experience} role(s) ·{" "}
        {overview.counts.education} education · {overview.counts.skills} skill(s) ·{" "}
        <Link href="/profile/resume">Import a resume</Link>
      </p>
    </div>
  );
}
