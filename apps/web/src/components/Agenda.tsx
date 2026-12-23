import Link from "next/link";

import type { ApplicationOverview, PrepOverview } from "@/lib/api/types";
import { INTERVIEW_KIND_LABELS } from "@/lib/applications";
import { agenda } from "@/lib/next-actions";
import { progressText } from "@/lib/prep";

import { DateLeaf, When } from "./When";

/** Interviews and follow-ups in one list, by date, overdue first. */
export function Agenda({
  overview,
  prep = null,
  now,
  limit,
}: {
  overview: ApplicationOverview;
  prep?: PrepOverview | null;
  now: Date;
  limit?: number;
}) {
  const all = agenda(overview, now);
  const items = all.slice(0, limit);
  const rest = all.length - items.length;
  if (!all.length)
    return (
      <p className="small muted">
        Nothing scheduled. Interview dates and follow-ups you add to an application appear here.
      </p>
    );
  return (
    <ul className="agenda" aria-label="Interviews and follow-ups">
      {items.map((item) => {
        const plan =
          item.kind === "interview"
            ? prep?.plans.find((p) => p.application_id === item.applicationId)
            : undefined;
        return (
          <li key={item.key} className="with-when" data-overdue={item.overdue}>
            <DateLeaf iso={item.at} />
            <div>
              <Link className="item__title" href={`/applications/${item.applicationId}`}>
                {item.kind === "interview" ? "Interview" : item.unsent ? "Apply" : "Follow up"}:{" "}
                {item.company}
              </Link>
              <p className="small muted">
                {item.overdue ? <span className="due">Overdue since </span> : null}
                <When mid={item.overdue} iso={item.at} />
                {item.interviewKind
                  ? `, ${(INTERVIEW_KIND_LABELS[item.interviewKind] ?? item.interviewKind).toLowerCase()}`
                  : ""}
              </p>
              {plan ? (
                <p className="small">
                  <Link href={`/prep/${plan.id}`}>Prepare: {progressText(plan.progress)}</Link>
                </p>
              ) : null}
            </div>
          </li>
        );
      })}
      {rest ? (
        <li>
          <Link className="small" href="/applications?view=list&sort=follow_up">
            {rest} more on your applications
          </Link>
        </li>
      ) : null}
    </ul>
  );
}
