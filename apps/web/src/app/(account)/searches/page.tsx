import { SavedSearchesList } from "@/components/SavedSearchesList";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Saved searches" };

export default async function SavedSearchesPage() {
  await requireLinkedAccount("/searches");
  const items = await me.savedSearches();
  return (
    <>
      <h1>Saved searches</h1>
      <p className="muted">
        With alerts on, new jobs matching a saved search are sent to your linked Telegram account
        and listed under Alerts. Up to 10 searches.
      </p>
      <SavedSearchesList initial={items} />
    </>
  );
}
