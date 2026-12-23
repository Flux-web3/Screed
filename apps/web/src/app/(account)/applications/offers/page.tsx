import Link from "next/link";

import { EmptyState } from "@/components/States";
import { PageHead } from "@/components/ui";
import { me } from "@/lib/api/server";
import { offerTerms } from "@/lib/applications";
import { requireLinkedAccount } from "@/lib/guard";

export const metadata = { title: "Offers" };

/** The offers side by side, in the user's own figures. Nothing is ranked or converted. */
export default async function OffersPage() {
  await requireLinkedAccount("/applications/offers");
  const offers = await me.offers();
  const terms = offers.map((offer) => offerTerms(offer));
  // A row that no offer says anything about only makes the table longer.
  const rows = (terms[0] ?? [])
    .map(([label], row) => ({ label, values: terms.map((t) => t[row]![1]) }))
    .filter((row) => row.values.some(Boolean));
  const currencies = new Set(offers.map((o) => o.currency).filter(Boolean));
  return (
    <>
      <PageHead title="Offers" lede="What each employer offers, as you recorded it." />
      {offers.length === 0 ? (
        <EmptyState title="No offers yet">
          <p>
            When an employer makes you an offer, open the application and choose{" "}
            <strong>Record an offer</strong>. Two or more offers are compared here.
          </p>
          <Link className="button button--secondary" href="/applications">
            Your applications
          </Link>
        </EmptyState>
      ) : (
        <div className="stack">
          <div className="table-wrap" role="region" aria-label="Your offers" tabIndex={0}>
            <table className="compare">
              <thead>
                <tr>
                  <td />
                  {offers.map((offer) => (
                    <th key={offer.application_id} scope="col">
                      <Link className="item__title" href={`/applications/${offer.application_id}`}>
                        {offer.company_name}
                      </Link>
                      <span className="muted">{offer.job_title}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.label}>
                    <th scope="row">{row.label}</th>
                    {row.values.map((value, i) => (
                      <td key={offers[i]!.application_id} className="description">
                        {value ?? <span className="muted">Not recorded</span>}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small muted">
            Pay per year is the amount times 1, 12 or 52. It is left out for hourly and daily pay,
            because that depends on the hours you work.
            {currencies.size > 1
              ? " These offers use different currencies. SCREED does not convert them."
              : ""}{" "}
            Only you can see this page.
          </p>
        </div>
      )}
    </>
  );
}
