import Link from "next/link";

import { Fold } from "@/components/Fold";
import { Meter, Tick } from "@/components/ui";
import { STATUS_ICONS, STATUS_LABELS, type CareerFit } from "@/lib/profile";

/** How the candidate's own profile lines up with one job (read-only, explained). */
export function CareerFitPanel({ fit }: { fit: CareerFit }) {
  const hasProfile =
    fit.counts.confirmed + fit.counts.unconfirmed > 0 || fit.related_experience.length > 0;
  return (
    <section className="panel" aria-labelledby="fit-title">
      <Fold
        id="fit-title"
        title="Your profile and this job"
        hint={
          fit.skills.length ? `${fit.counts.confirmed} of ${fit.skills.length} skills` : undefined
        }
      >
        {fit.skills.length ? (
          <Meter
            label="Listed skills you have confirmed"
            value={fit.counts.confirmed}
            max={fit.skills.length}
            half={fit.counts.unconfirmed}
            text={`${fit.counts.confirmed} of ${fit.skills.length}`}
          />
        ) : null}
        <p className="small muted">{fit.explanation}</p>
        {fit.skills.length ? (
          <ul className="list-plain small stack stack--tight" aria-label="Listed skills">
            {fit.skills.map((s) => (
              <li key={s.skill} className="with-tick">
                <Tick status={s.status}>{STATUS_ICONS[s.status]}</Tick>
                <span>
                  {s.skill}{" "}
                  <span className="muted">
                    {STATUS_LABELS[s.status]}
                    {s.evidence.length ? ` (${s.evidence.map((e) => e.label).join(", ")})` : ""}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        ) : null}
        {fit.requirements.length ? (
          <details>
            <summary>Requirements ({fit.requirements.length})</summary>
            <ul className="list-plain small stack stack--tight">
              {fit.requirements.map((r) => (
                <li key={r.text} className="with-tick">
                  <Tick status={r.status}>{STATUS_ICONS[r.status]}</Tick>
                  <div>
                    {r.text}
                    <div className="muted">
                      {STATUS_LABELS[r.status]}
                      {r.detail ? `: ${r.detail}` : ""}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          </details>
        ) : null}
        {fit.alignment.length ? (
          <ul className="list-plain small stack stack--tight" aria-label="Preference alignment">
            {fit.alignment.map((a) => (
              <li key={a.key}>
                <strong>{a.label}:</strong> {a.message}
              </li>
            ))}
          </ul>
        ) : null}
        <p className="small muted">{fit.note}</p>
        {!hasProfile ? (
          <p className="small">
            <Link href="/profile">Build your profile</Link> to see which requirements it shows.
          </p>
        ) : (
          <p className="small">
            <Link href="/profile/skills">Update your skills</Link>
          </p>
        )}
      </Fold>{" "}
    </section>
  );
}
