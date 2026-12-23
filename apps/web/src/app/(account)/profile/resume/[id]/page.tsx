import Link from "next/link";
import { notFound } from "next/navigation";

import { ResumeActions } from "@/components/ResumeActions";
import { ResumeReview } from "@/components/ResumeReview";
import { ApiError } from "@/lib/api/errors";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { setupProgress, setupSteps } from "@/lib/onboarding";
import { WARNING_LABELS } from "@/lib/profile";

export const metadata = { title: "Review resume" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function ResumePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireLinkedAccount(`/profile/resume/${UUID.test(id) ? id : ""}`);
  if (!UUID.test(id)) notFound();
  const resume = await me.resume(id).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  });
  if (!resume) notFound();
  // People who came from setup need the way back to it.
  const completeness = await me.completeness().catch(() => null);
  const setup = completeness
    ? setupProgress(setupSteps({ sections: completeness.sections, resumes: 1, alertsOn: false }))
    : null;
  return (
    <div className="stack narrow">
      <PageHead
        title={resume.label || resume.filename}
        crumbs={[{ href: "/profile/resume", label: "Resume import" }]}
        lede="Accept what is right, correct what is not, and reject the rest."
        actions={
          setup && !setup.complete ? (
            <Link className="button button--secondary" href="/onboarding">
              Continue setup
            </Link>
          ) : undefined
        }
      />
      {resume.status === "failed" ? (
        <p className="notice notice--error" role="alert">
          {resume.error_message ?? "This file could not be read."}
        </p>
      ) : null}
      {resume.warnings.map((w) => (
        <p key={w} className="notice notice--warning small">
          {WARNING_LABELS[w] ?? w}
        </p>
      ))}
      {resume.status === "reviewed" ? (
        <p className="notice notice--success">
          Review finished. Only the items you accepted were kept.{" "}
          <Link href="/profile/experience">See your profile</Link>
        </p>
      ) : null}
      <ResumeReview resume={resume} />
      <ResumeActions resume={resume} />
    </div>
  );
}
