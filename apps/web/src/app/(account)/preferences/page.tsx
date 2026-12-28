import { PreferenceManager } from "@/components/PreferenceManager";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";
import { MAX_PROFILES } from "@/lib/preferences";
import type { RawParams } from "@/lib/search";

export const metadata = { title: "Preferences" };

export default async function PreferencesPage({
  searchParams,
}: {
  searchParams: Promise<RawParams>;
}) {
  await requireLinkedAccount("/preferences", searchParams);
  const [profiles, asked] = await Promise.all([me.preferences(), searchParams]);
  const editing = profiles.find((profile) => profile.id === asked.edit) ?? null;
  const adding = asked.new !== undefined && profiles.length < MAX_PROFILES;
  return (
    <>
      <PageHead
        title="Preference profiles"
        lede="You can have up to 5. Each profile describes a kind of job you want. SCREED ranks open jobs against your active profiles. The default one is used on job pages."
      />
      <PreferenceManager profiles={profiles} startWith={editing} startOpen={adding} />
    </>
  );
}
