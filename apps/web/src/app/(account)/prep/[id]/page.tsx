import { notFound } from "next/navigation";

import { PrepPlanView } from "@/components/PrepPlanView";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Preparation plan" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function PrepPlanPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireLinkedAccount(`/prep/${UUID.test(id) ? id : ""}`);
  if (!UUID.test(id)) notFound();
  const plan = await me.prepPlan(id).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  });
  if (!plan) notFound();
  const answers = await me.starAnswers(id);
  return <PrepPlanView plan={plan} answers={answers} />;
}
