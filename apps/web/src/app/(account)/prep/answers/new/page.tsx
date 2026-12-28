import { StarAnswerEditor } from "@/components/StarAnswerEditor";
import { PageHead } from "@/components/ui";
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
  await requireLinkedAccount("/prep/answers/new", searchParams);
  const { plan, question } = await searchParams;
  const planId = plan && UUID.test(plan) ? plan : undefined;
  const detail = planId ? await me.prepPlan(planId).catch(() => null) : null;
  const q = detail?.questions.find((item) => item.id === question);
  return (
    <div className="narrow">
      <PageHead
        title="New STAR answer"
        crumbs={[
          detail
            ? { href: `/prep/${detail.id}`, label: detail.title }
            : { href: "/prep/answers", label: "Answer library" },
        ]}
      />
      <StarAnswerEditor
        options={await linkOptions()}
        planId={detail ? detail.id : undefined}
        questionId={q?.id}
        questionText={q?.text}
      />
    </div>
  );
}
