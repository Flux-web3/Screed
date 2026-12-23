import { RecordEditor } from "@/components/RecordEditor";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { KINDS } from "@/lib/profile";

export const metadata = { title: "Experience and education" };

export default async function ExperiencePage() {
  await requireLinkedAccount("/profile/experience");
  const lists = await Promise.all(KINDS.map((k) => me.profileRecords(k.kind)));
  return (
    <div className="stack narrow">
      <PageHead
        title="Experience and education"
        lede="Save as much or as little as you like. Only the first field of each entry is required."
      />
      {KINDS.map((spec, index) => (
        <RecordEditor key={spec.kind} kind={spec.kind} records={lists[index] ?? []} />
      ))}
    </div>
  );
}
