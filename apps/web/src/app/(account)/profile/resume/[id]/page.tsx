import Link from "next/link";
import { notFound } from "next/navigation";

import { ResumeActions } from "@/components/ResumeActions";
import { ResumeReview } from "@/components/ResumeReview";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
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
  return (
    <div className="stack">
      <p>
        <Link href="/profile/resume">← All imports</Link>
      </p>
      <h2 style={{ margin: 0 }}>{resume.label || resume.filename}</h2>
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
