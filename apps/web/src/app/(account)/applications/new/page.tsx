import { ApplicationForm } from "@/components/ApplicationForm";
import { PageHead } from "@/components/ui";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Add application" };

export default async function NewApplicationPage() {
  await requireLinkedAccount("/applications/new");
  return (
    <div className="narrow">
      <PageHead
        title="Add an application"
        crumbs={[{ href: "/applications", label: "Applications" }]}
        lede="For a job you found outside SCREED, whether you have applied or are about to. For a job listed here, open it and choose “Track application” so the listing stays linked."
      />
      <ApplicationForm today={new Date().toISOString().slice(0, 10)} />
    </div>
  );
}
