import Link from "next/link";

import { ProfileIntroForm } from "@/components/ProfileIntroForm";
import { Meter, PageHead, Score, Panel, Tick } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import type { Completeness } from "@/lib/profile";

export const metadata = { title: "Profile" };

export default async function ProfilePage() {
  await requireLinkedAccount("/profile");
  const [overview, profile] = await Promise.all([me.profileOverview(), me.profile()]);
  const c = overview.completeness as unknown as Completeness;
  const done = c.sections.filter((s) => s.done).length;
  const facts = [
    ["Roles", overview.counts.experience],
    ["Education", overview.counts.education],
    ["Skills", overview.counts.skills],
    ["Skills with evidence", c.evidenced_skills],
  ] as const;
  return (
    <>
      <PageHead
        title="Your profile"
        lede="Private to you. SCREED has no public profiles and no recruiter access."
        actions={
          <Link className="button button--secondary" href="/profile/resume">
            Import a resume
          </Link>
        }
      />
      {overview.resumes_pending_review ? (
        <p className="notice notice--warning profile-pending">
          {c.pending_review_items} item{c.pending_review_items === 1 ? "" : "s"} from your resume{" "}
          {c.pending_review_items === 1 ? "is" : "are"} waiting for your review.{" "}
          <Link href="/profile/resume">Review them</Link>
        </p>
      ) : null}
      <div className="split">
        <div className="stack">
          <Panel title="Profile completeness" id="completeness-title">
            <div className="profile-score">
              <Score label="Profile completeness" value={c.score} text="out of 100" large />
              <Meter
                label="Sections complete"
                value={done}
                max={c.sections.length}
                text={`${done} of ${c.sections.length} sections complete`}
              />
              <p className="small muted">{c.explanation}</p>
            </div>
            <ul className="rows" aria-label="Sections">
              {c.sections.map((s) => (
                <li key={s.key} className="with-tick">
                  <Tick status={s.done ? "done" : "missing"} />
                  <div className="item">
                    <div className="item__main">
                      <span>
                        <span className="visually-hidden">{s.done ? "Done: " : "To do: "}</span>
                        <Link className="item__title" href={s.action}>
                          {s.label}
                        </Link>
                      </span>
                      <span className="small muted">{s.detail}</span>
                    </div>
                    <span className="small muted num phone-hide">{s.weight} points</span>
                  </div>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
        <div className="stack">
          <section aria-labelledby="intro-title" className="stack stack--tight">
            <h2 id="intro-title">Headline and summary</h2>
            <ProfileIntroForm profile={profile} />
          </section>
          <Panel title="In your profile" id="counts-title" fold>
            <dl className="counts">
              {facts.map(([name, value]) => (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd className="num">{value ?? 0}</dd>
                </div>
              ))}
            </dl>
            <p className="small muted">
              Version {overview.profile_version}
              {c.unconfirmed_skills
                ? `. ${c.unconfirmed_skills} skill${c.unconfirmed_skills === 1 ? "" : "s"} not confirmed yet`
                : ""}
            </p>
          </Panel>
        </div>
      </div>
    </>
  );
}
