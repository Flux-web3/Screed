import { AccountPanel } from "@/components/AccountPanel";
import { me } from "@/lib/api/server";
import { requireAccount } from "@/lib/guard";

export const metadata = { title: "Account" };

export default async function AccountPage() {
  const account = await requireAccount("/account");
  const profile = await me.profile();
  return (
    <>
      <h1>Account</h1>
      <AccountPanel account={account} profile={profile} />
    </>
  );
}
