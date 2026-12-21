import { notFound } from "next/navigation";

import { PracticeRunner } from "@/components/PracticeRunner";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Practice session" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function PracticeSessionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireLinkedAccount(`/prep/practice/${UUID.test(id) ? id : ""}`);
  if (!UUID.test(id)) notFound();
  const session = await me.practiceSession(id).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  });
  if (!session) notFound();
  return <PracticeRunner initial={session} />;
}
