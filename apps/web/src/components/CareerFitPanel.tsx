import Link from "next/link";

import { STATUS_ICONS, STATUS_LABELS, type CareerFit } from "@/lib/profile";

/** How the candidate's own profile lines up with one job (read-only, explained). */
export function CareerFitPanel({ fit }: { fit: CareerFit }) {
  const hasProfile =
    fit.counts.confirmed + fit.counts.unconfirmed > 0 || fit.related_experience.length > 0;
  return (
    <section className="card stack" aria-labelledby="fit-title" style={{ gap: 8 }}>
      <h2 id="fit-title" style={{ margin: 0 }}>
        Your profile and this job
      </h2>
      <p className="small">{fit.explanation}</p>
      {fit.skills.length ? (
        <ul className="list-plain small" aria-label="Listed skills">
          {fit.skills.map((s) => (
            <li key={s.skill} title={STATUS_LABELS[s.status]}>
              <span aria-hidden="true">{STATUS_ICONS[s.status]}</span> {s.skill}{" "}
              <span className="muted">— {STATUS_LABELS[s.status]}</span>
              {s.evidence.length ? (
                <span className="muted"> ({s.evidence.map((e) => e.label).join(", ")})</span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {fit.requirements.length ? (
        <details>
          <summary className="small">Requirements ({fit.requirements.length})</summary>
          <ul className="list-plain small stack" style={{ gap: 4, marginTop: 6 }}>
            {fit.requirements.map((r) => (
              <li key={r.text}>
                <span aria-hidden="true">{STATUS_ICONS[r.status]}</span> {r.text}
                <div className="muted">
                  {STATUS_LABELS[r.status]}
                  {r.detail ? ` — ${r.detail}` : ""}
                </div>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {fit.alignment.length ? (
        <ul className="list-plain small" aria-label="Preference alignment">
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
    </section>
  );
}
