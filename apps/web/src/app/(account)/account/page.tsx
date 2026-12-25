import Link from "next/link";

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
      {account.roles.includes("owner") ? (
        <p className="notice">
          <Link href="/owner">Open the owner’s dashboard</Link>
        </p>
      ) : null}
      <AccountPanel account={account} profile={profile} />
    </>
  );
}
