import Link from "next/link";

import { ApplicationForm } from "@/components/ApplicationForm";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Add application" };

export default async function NewApplicationPage() {
  await requireLinkedAccount("/applications/new");
  return (
    <>
      <p>
        <Link href="/applications">← Applications</Link>
      </p>
      <h1>Add an application</h1>
      <p className="muted">
        For an application you made outside SCREED. For a job listed on SCREED, open the job and
        choose <strong>Track application</strong> so the listing stays linked.
      </p>
      <ApplicationForm today={new Date().toISOString().slice(0, 10)} />
    </>
  );
}
