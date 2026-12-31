import Link from "next/link";

import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { DateLeaf, When } from "@/components/When";
import { me } from "@/lib/api/server";
import { INTERVIEW_KIND_LABELS } from "@/lib/applications";
import { requireLinkedAccount } from "@/lib/guard";
import { progressText } from "@/lib/prep";

export const metadata = { title: "Interviews" };

export default async function InterviewsPage() {
  await requireLinkedAccount("/applications/interviews");
  // Without the preparation plans the page still shows the dates.
  const [interviews, prep] = await Promise.all([me.interviews(), me.prep().catch(() => null)]);
  return (
    <>
      <PageHead title="Interviews" lede="Every interview still to come, the next one first." />
      {interviews.length === 0 ? (
        <EmptyState title="No interviews to come">
          <p>
            Open one of your <Link href="/applications">applications</Link> and add the interview
            there. It then appears here and in Telegram with /interviews.
          </p>
        </EmptyState>
      ) : (
        <ul className="agenda" aria-label="Interviews to come">
          {interviews.map((interview) => {
            const plan = prep?.plans.find((p) => p.application_id === interview.application_id);
            const kind = INTERVIEW_KIND_LABELS[interview.kind] ?? interview.kind;
            return (
              <li key={interview.id} className="with-when">
                <DateLeaf iso={interview.scheduled_at} />
                <div>
                  <Link className="item__title" href={`/applications/${interview.application_id}`}>
                    {interview.job_title}, {interview.company_name}
                  </Link>
                  <p className="small muted">
                    <When iso={interview.scheduled_at} />, {kind.toLowerCase()}
                    {interview.duration_minutes ? `, ${interview.duration_minutes} minutes` : ""}
                  </p>
                  {interview.location ? <p className="small">{interview.location}</p> : null}
                  {plan ? (
                    <p className="small">
                      <Link href={`/prep/${plan.id}`}>Prepare: {progressText(plan.progress)}</Link>
                    </p>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
