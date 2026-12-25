import Link from "next/link";
import { notFound } from "next/navigation";

import { SupportContactsEditor } from "@/components/SupportContactsEditor";
import { PageHead } from "@/components/ui";
import { ApiError } from "@/lib/api/errors";
import { me } from "@/lib/api/server";
import type { SupportContactOut } from "@/lib/api/types";
import { requireAccount } from "@/lib/guard";

export const metadata = { title: "Support contacts" };

export default async function SupportContactsPage() {
  await requireAccount("/owner/contacts");
  let contacts: SupportContactOut[];
  try {
    contacts = await me.supportContacts();
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 404) notFound();
    throw caught;
  }
  return (
    <div className="stack narrow">
      <PageHead
        title="Support contacts"
        crumbs={[{ href: "/owner", label: "Owner’s dashboard" }]}
        lede={
          <>
            Everyone can read the contacts that are on, on the{" "}
            <Link href="/support">Support page</Link>.
          </>
        }
      />
      <SupportContactsEditor contacts={contacts} />
    </div>
  );
}
