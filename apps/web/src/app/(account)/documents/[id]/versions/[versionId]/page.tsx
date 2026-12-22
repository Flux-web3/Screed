import { notFound } from "next/navigation";

import { DocumentEditor } from "@/components/DocumentEditor";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Document version" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function DocumentVersionPage({
  params,
}: {
  params: Promise<{ id: string; versionId: string }>;
}) {
  const { id, versionId } = await params;
  await requireLinkedAccount("/documents");
  if (!UUID.test(id) || !UUID.test(versionId)) notFound();
  const doc = await me.documentVersion(id, versionId).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  });
  if (!doc) notFound();
  return <DocumentEditor key={doc.current.id} doc={doc} readOnly />;
}
