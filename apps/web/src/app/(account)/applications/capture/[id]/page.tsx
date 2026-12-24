import { notFound, redirect } from "next/navigation";

import { CaptureReview } from "@/components/CaptureReview";
import { PageHead } from "@/components/ui";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Check the vacancy" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function CapturePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireLinkedAccount(UUID.test(id) ? `/applications/capture/${id}` : "/applications/new");
  if (!UUID.test(id)) notFound();
  const capture = await me.capture(id).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  });
  if (!capture) notFound();
  // Confirmed already, perhaps in the bot.
  if (capture.application_id) redirect(`/applications/${capture.application_id}`);
  return (
    <div className="narrow">
      <PageHead
        title="Check the vacancy"
        crumbs={[
          { href: "/applications", label: "Applications" },
          { href: "/applications/new", label: "Add a job" },
        ]}
        lede="Nothing is in your applications until you save it here."
      />
      <CaptureReview capture={capture} />
    </div>
  );
}
