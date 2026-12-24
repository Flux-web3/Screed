"use client";
/** The offer an application led to: its terms, the answer due, and private notes. */
import Link from "next/link";
import { Fragment, type FormEvent } from "react";

import type { ApplicationDetail, OfferOut } from "@/lib/api/types";
import {
  EMPLOYMENT_LABELS,
  OFFER_STATUS_LABELS,
  PERIOD_LABELS,
  WORK_MODE_LABELS,
  isUnsent,
  offerTerms,
} from "@/lib/applications";

import { Reveal, Section, formValues, type Send } from "./application-kit";

function OfferFields({ offer }: { offer: OfferOut | null }) {
  const choice = (name: string, label: string, value: string, options: Record<string, string>) => (
    <div className="field">
      <label htmlFor={`o-${name}`}>{label}</label>
      <select id={`o-${name}`} name={name} defaultValue={value}>
        {name === "status" ? null : <option value="">Not given</option>}
        {Object.entries(options).map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </div>
  );
  const day = (name: "received_on" | "respond_by" | "start_on", label: string) => (
    <div className="field">
      <label htmlFor={`o-${name}`}>{label}</label>
      <input id={`o-${name}`} name={name} type="date" defaultValue={offer?.[name] ?? ""} />
    </div>
  );
  const area = (name: "extra_pay" | "benefits" | "notes", label: string, maxLength: number) => (
    <div className="field">
      <label htmlFor={`o-${name}`}>{label}</label>
      <textarea
        id={`o-${name}`}
        name={name}
        rows={2}
        maxLength={maxLength}
        defaultValue={offer?.[name] ?? ""}
      />
    </div>
  );
  return (
    <>
      <div className="grid-2">
        {choice("status", "State of the offer", offer?.status ?? "open", OFFER_STATUS_LABELS)}
        {day("respond_by", "Answer it by")}
        <div className="field">
          <label htmlFor="o-amount">Pay offered</label>
          <input
            id="o-amount"
            name="amount"
            type="number"
            min={0}
            step="any"
            inputMode="decimal"
            defaultValue={offer?.amount ?? ""}
          />
        </div>
        <div className="field">
          <label htmlFor="o-currency">Currency</label>
          <input
            id="o-currency"
            name="currency"
            maxLength={3}
            pattern="[A-Za-z]{3}"
            autoCapitalize="characters"
            placeholder="NGN"
            title="Three letters, such as NGN, USD or EUR"
            defaultValue={offer?.currency ?? ""}
          />
        </div>
        {choice("pay_period", "Paid", offer?.pay_period ?? "", PERIOD_LABELS)}
        <div className="field">
          <label htmlFor="o-location">Place of work</label>
          <input
            id="o-location"
            name="location"
            maxLength={200}
            defaultValue={offer?.location ?? ""}
          />
        </div>
        {choice("work_mode", "Arrangement", offer?.work_mode ?? "", WORK_MODE_LABELS)}
        {choice("employment_type", "Contract", offer?.employment_type ?? "", EMPLOYMENT_LABELS)}
        {day("start_on", "Start date")}
        {day("received_on", "Day you received it")}
      </div>
      {area("extra_pay", "Bonus and other pay", 1000)}
      {area("benefits", "Benefits", 5000)}
      {area("notes", "Negotiation and other private notes", 20000)}
    </>
  );
}

function offerBody(form: HTMLFormElement) {
  const v = formValues(form);
  return { ...v, currency: v.currency?.toUpperCase() ?? null };
}

export function ApplicationOffer({
  app,
  send,
  busy,
}: {
  app: ApplicationDetail;
  send: Send;
  busy: boolean;
}) {
  const offer = app.offer;
  if (!offer && isUnsent(app.status)) return null;
  return (
    <Section title="Offer">
      {offer ? (
        <>
          <dl className="deflist deflist--wide">
            {offerTerms(offer).map(([label, value]) =>
              value ? (
                <Fragment key={label}>
                  <dt>{label}</dt>
                  <dd className="description">{value}</dd>
                </Fragment>
              ) : null,
            )}
          </dl>
          <Link className="small" href="/applications/offers">
            Compare your offers
          </Link>
        </>
      ) : (
        <p className="small muted">No offer recorded.</p>
      )}
      <Reveal label={offer ? "Change the offer" : "Record an offer"}>
        {(close) => (
          <form
            className="form"
            aria-label={offer ? "Change the offer" : "Record an offer"}
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              if (await send("/offer", "PUT", offerBody(e.currentTarget))) close();
            }}
          >
            <OfferFields offer={offer} />
            <p className="hint">
              Only you can see this. Pay and notes are never sent to Telegram or put in a reminder.
            </p>
            <span className="row">
              <button className="button button--small" type="submit" disabled={busy}>
                Save offer
              </button>
              {offer ? (
                <button
                  type="button"
                  className="button button--small button--danger"
                  disabled={busy}
                  onClick={() => {
                    if (window.confirm("Delete the offer's details? The history stays."))
                      void send("/offer", "DELETE");
                  }}
                >
                  Delete offer
                </button>
              ) : null}
            </span>
          </form>
        )}
      </Reveal>
    </Section>
  );
}
