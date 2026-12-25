import Link from "next/link";

import type { ApplicationOverview, PrepOverview } from "@/lib/api/types";
import { INTERVIEW_KIND_LABELS } from "@/lib/applications";
import { formatDate } from "@/lib/format";
import { agenda, type AgendaItem } from "@/lib/next-actions";
import { progressText } from "@/lib/prep";

import { DateLeaf, When } from "./When";

function title(item: AgendaItem): string {
  if (item.kind === "interview")
    return item.interviewKind === "assessment" ? "Assessment" : "Interview";
  if (item.kind === "offer") return "Answer the offer";
  if (item.kind === "suggested") return "Suggested follow-up";
  return item.kind === "deadline" || item.unsent ? "Apply" : "Follow up";
}

/** Interviews, follow-ups and last days to apply in one list, by date, overdue first. */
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
        Nothing scheduled. Interviews, follow-ups and closing dates of your applications appear
        here.
      </p>
    );
  return (
    <ul className="agenda" aria-label="Interviews, follow-ups and deadlines">
      {items.map((item) => {
        const plan =
          item.kind === "interview"
            ? prep?.plans.find((p) => p.application_id === item.applicationId)
            : undefined;
        return (
          <li key={item.key} className="with-when" data-overdue={item.overdue}>
            <DateLeaf iso={item.at} dayOnly={item.on !== undefined} />
            <div>
              <Link className="item__title" href={`/applications/${item.applicationId}`}>
                {title(item)}: {item.company}
              </Link>
              <p className="small muted">
                {item.on ? (
                  <>
                    {item.kind === "suggested" ? (
                      new Date(item.at) < new Date() ? (
                        "Suggested since "
                      ) : (
                        "From "
                      )
                    ) : item.overdue ? (
                      <span className="due">Passed on </span>
                    ) : (
                      "Last day is "
                    )}
                    {formatDate(item.on)}
                  </>
                ) : (
                  <>
                    {item.overdue ? <span className="due">Overdue since </span> : null}
                    <When mid={item.overdue} iso={item.at} />
                  </>
                )}
                {item.interviewKind && item.interviewKind !== "assessment"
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
          <Link className="small" href="/applications/calendar">
            {rest} more in your calendar
          </Link>
        </li>
      ) : null}
    </ul>
  );
}
