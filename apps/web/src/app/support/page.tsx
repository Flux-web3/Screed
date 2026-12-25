import type { Metadata } from "next";

import { PageHead } from "@/components/ui";
import { getSupport } from "@/lib/api/server";
import { CONTACT_KINDS } from "@/lib/support";

export const metadata: Metadata = {
  title: "Support",
  description: "How to reach the people behind SCREED.",
  alternates: { canonical: "/support" },
};
export const dynamic = "force-dynamic";

/** The contacts the owner has switched on, in the owner's order. */
export default async function SupportPage() {
  const contacts = await getSupport();
  return (
    <div className="stack narrow">
      <PageHead title="Support" lede="How to reach the people behind SCREED." />
      {contacts.length ? (
        <ul className="rows panel">
          {contacts.map((contact) => {
            const web = contact.href.startsWith("https:");
            return (
              <li key={contact.id} className="item">
                <div className="item__main">
                  <a
                    className="item__title"
                    href={contact.href}
                    {...(web ? { target: "_blank", rel: "noopener noreferrer" } : {})}
                  >
                    {contact.label}
                    {web ? <span className="visually-hidden"> (opens in a new tab)</span> : null}
                  </a>
                  <span className="small support-value">
                    {CONTACT_KINDS[contact.kind].name}: {contact.value}
                  </span>
                  {contact.note ? <span className="small muted">{contact.note}</span> : null}
                </div>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="notice">There is no support contact at the moment.</p>
      )}
      <p className="small muted">
        SCREED never asks for your password or a sign-in code. Questions about an application go to
        the employer: SCREED only links to the advert.
      </p>
    </div>
  );
}
