import { ApplicationForm } from "@/components/ApplicationForm";
import { CaptureDrafts, CaptureStart } from "@/components/CaptureStart";
import { PageHead, Panel } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Add a job" };

export default async function NewApplicationPage() {
  await requireLinkedAccount("/applications/new");
  const drafts = await me.captures();
  return (
    <div className="narrow stack stack--loose">
      <PageHead
        title="Add a job from elsewhere"
        crumbs={[{ href: "/applications", label: "Applications" }]}
        lede="Whether you have applied or are about to. For a job listed here, open it and choose “Track application” so the listing stays linked."
      />
      <CaptureDrafts drafts={drafts} />
      <Panel title="Let SCREED read the vacancy" id="read-title">
        <CaptureStart />
      </Panel>
      <section className="stack" aria-labelledby="hand-title">
        <h2 id="hand-title">Or fill it in yourself</h2>
        <ApplicationForm today={new Date().toISOString().slice(0, 10)} />
      </section>
    </div>
  );
}
