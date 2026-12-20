import { PreferenceManager } from "@/components/PreferenceManager";
import { me } from "@/lib/api/server";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Preferences" };

export default async function PreferencesPage() {
  await requireLinkedAccount("/preferences");
  const profiles = await me.preferences();
  return (
    <>
      <h1>Preference profiles</h1>
      <p className="muted">
        Each profile describes a kind of job you want. SCREED ranks open jobs against your active
        profiles; the default profile is used on job pages.
      </p>
      <PreferenceManager profiles={profiles} />
    </>
  );
}
