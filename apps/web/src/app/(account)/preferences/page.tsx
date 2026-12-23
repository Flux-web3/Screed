import { PreferenceManager } from "@/components/PreferenceManager";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Preferences" };

export default async function PreferencesPage() {
  await requireLinkedAccount("/preferences");
  const profiles = await me.preferences();
  return (
    <>
      <PageHead
        title="Preference profiles"
        lede="Each profile describes a kind of job you want. SCREED ranks open jobs against your active profiles. The default one is used on job pages."
      />
      <PreferenceManager profiles={profiles} />
    </>
  );
}
