import { notFound } from "next/navigation";

import { DocumentEditor } from "@/components/DocumentEditor";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Document" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function DocumentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireLinkedAccount(`/documents/${UUID.test(id) ? id : ""}`);
  if (!UUID.test(id)) notFound();
  const doc = await me.document(id).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  });
  if (!doc) notFound();
  return <DocumentEditor key={doc.id} doc={doc} />;
}
