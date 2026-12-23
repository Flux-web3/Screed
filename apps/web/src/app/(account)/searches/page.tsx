import { SavedSearchesList } from "@/components/SavedSearchesList";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Saved searches" };

export default async function SavedSearchesPage() {
  await requireLinkedAccount("/searches");
  const items = await me.savedSearches();
  return (
    <>
      <PageHead
        title="Saved searches"
        lede="With alerts on, new jobs that match are sent to you on Telegram. You can keep up to 10."
      />
      <SavedSearchesList initial={items} />
    </>
  );
}
