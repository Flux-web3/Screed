import Link from "next/link";
import { notFound } from "next/navigation";

import { AnswerActions } from "@/components/AnswerActions";
import { StarAnswerEditor } from "@/components/StarAnswerEditor";
import { PageHead } from "@/components/ui";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { linkOptions } from "@/lib/prep-server";

export const metadata = { title: "STAR answer" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function AnswerPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireLinkedAccount(`/prep/answers/${UUID.test(id) ? id : ""}`);
  if (!UUID.test(id)) notFound();
  const answer = await me.starAnswer(id).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  });
  if (!answer) notFound();
  const [options, overview] = await Promise.all([linkOptions(), me.prep()]);
  return (
    <>
      <PageHead
        title={answer.title}
        crumbs={[{ href: "/prep/answers", label: "Answer library" }]}
        actions={
          answer.plan_id ? (
            <Link className="button button--secondary" href={`/prep/${answer.plan_id}`}>
              Open its plan
            </Link>
          ) : null
        }
      >
        {answer.base_answer_id && (
          <p className="small muted">
            Job-specific version of{" "}
            <Link href={`/prep/answers/${answer.base_answer_id}`}>a library answer</Link>.
          </p>
        )}
      </PageHead>
      <StarAnswerEditor answer={answer} options={options}>
        <AnswerActions
          answer={answer}
          plans={overview.plans.map((p) => ({ id: p.id, title: p.title }))}
        />
      </StarAnswerEditor>
    </>
  );
}
