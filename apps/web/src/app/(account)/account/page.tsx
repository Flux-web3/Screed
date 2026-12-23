import { AccountPanel } from "@/components/AccountPanel";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { requireAccount } from "@/lib/guard";

export const metadata = { title: "Account" };

export default async function AccountPage() {
  const account = await requireAccount("/account");
  const profile = await me.profile();
  return (
    <>
      <PageHead title="Account" lede="Sign-in, your details, and control over your data." />
      <AccountPanel account={account} profile={profile} />
    </>
  );
}
