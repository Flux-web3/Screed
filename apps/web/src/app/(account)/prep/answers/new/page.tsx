import Link from "next/link";

import { StarAnswerEditor } from "@/components/StarAnswerEditor";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { linkOptions } from "@/lib/prep-server";

export const metadata = { title: "New STAR answer" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function NewAnswerPage({
  searchParams,
}: {
  searchParams: Promise<{ plan?: string; question?: string }>;
}) {
  await requireLinkedAccount("/prep/answers/new");
  const { plan, question } = await searchParams;
  const planId = plan && UUID.test(plan) ? plan : undefined;
  const detail = planId ? await me.prepPlan(planId).catch(() => null) : null;
  const q = detail?.questions.find((item) => item.id === question);
  return (
    <div className="stack" style={{ gap: 12 }}>
      <p className="small">
        {detail ? (
          <Link href={`/prep/${detail.id}`}>Back to {detail.title}</Link>
        ) : (
          <Link href="/prep/answers">Answer library</Link>
        )}
      </p>
      <h1>New STAR answer</h1>
      <StarAnswerEditor
        options={await linkOptions()}
        planId={detail ? detail.id : undefined}
        questionId={q?.id}
        questionText={q?.text}
      />
    </div>
  );
}
