import { notFound } from "next/navigation";

import { ApplicationDetailView } from "@/components/ApplicationDetailView";
import { ApplicationMaterials } from "@/components/ApplicationMaterials";
import { ApplicationPrep } from "@/components/ApplicationPrep";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Application" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function ApplicationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireLinkedAccount(`/applications/${UUID.test(id) ? id : ""}`);
  if (!UUID.test(id)) notFound();
  const app = await me.application(id).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  });
  if (!app) notFound();
  const [resumes, plans] = await Promise.all([
    me.resumes().catch(() => []),
    me.prepPlansFor(id).catch(() => []),
  ]);
  return (
    <div className="stack">
      <ApplicationDetailView app={app} />
      <ApplicationPrep app={app} plans={plans} />
      <ApplicationMaterials app={app} resumes={resumes} />
    </div>
  );
}
