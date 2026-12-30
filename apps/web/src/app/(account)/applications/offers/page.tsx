import Link from "next/link";

import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import type { OfferListItem } from "@/lib/api/types";
import { DECISION_LABELS, offerText } from "@/lib/applications";
import { formatDate } from "@/lib/format";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Offers" };

/** What the user wrote down, under the same headings for every offer. */
function facts(offer: OfferListItem): [string, string][] {
  const pay = offerText(offer);
  const year =
    offer.amount_per_year && offer.pay_period !== "year"
      ? `${offer.currency} ${offer.amount_per_year.toLocaleString("en")}`
      : null;
  const all: [string, string | null][] = [
    ["Pay", pay ?? "Not written down"],
    ["Over a year", year],
    ["Answer by", offer.respond_by && formatDate(offer.respond_by)],
    ["Starts", offer.start_on && formatDate(offer.start_on)],
    ["Location", offer.location],
    ["Benefits", offer.benefits],
    ["Notes", offer.notes],
  ];
  return all.filter((fact): fact is [string, string] => Boolean(fact[1]));
}

export default async function OffersPage() {
  await requireLinkedAccount("/applications/offers");
  const offers = await me.offers();
  const currencies = new Set(offers.filter((o) => o.amount).map((o) => o.currency));
  return (
    <>
      <PageHead title="Offers" lede="Those still to answer first, the most urgent at the top." />
      {offers.length === 0 ? (
        <EmptyState title="No offers yet">
          <p>
            When an employer makes you an offer, open that{" "}
            <Link href="/applications">application</Link> and write it down there. Several offers
            then stand here side by side.
          </p>
        </EmptyState>
      ) : (
        <div className="stack">
          <p className="small muted">
            Amounts are as you entered them, before tax.
            {currencies.size > 1
              ? " They are in different currencies, and SCREED does not convert them."
              : ""}
          </p>
          <ul className="offers" aria-label="Offers">
            {offers.map((offer) => (
              <li key={offer.application_id} className="panel">
                <h2>
                  <Link href={`/applications/${offer.application_id}`}>{offer.job_title}</Link>
                </h2>
                <p>{offer.company_name}</p>
                <p className="small muted">
                  {DECISION_LABELS[offer.decision]}
                  {offer.decided_on ? `, ${formatDate(offer.decided_on)}` : ""}
                  {offer.archived ? ", archived" : ""}
                </p>
                <dl>
                  {facts(offer).map(([name, value]) => (
                    <div key={name}>
                      <dt>{name}</dt>
                      <dd className={name === "Benefits" || name === "Notes" ? "description" : ""}>
                        {value}
                      </dd>
                    </div>
                  ))}
                </dl>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}
