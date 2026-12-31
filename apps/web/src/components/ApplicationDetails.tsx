"use client";

import type { FormEvent } from "react";

import type { ContactOut, OfferOut } from "@/lib/api/types";
import { DECISION_LABELS, PERIOD_LABELS, offerText } from "@/lib/applications";
import { formatDate } from "@/lib/format";

import { Section, formValues, type Send } from "./ApplicationDetailView";

type Props = { send: Send; busy: boolean };

function ContactFields({ of }: { of?: ContactOut }) {
  const id = (name: string) => `c-${name}${of ? `-${of.id}` : ""}`;
  const fields = [
    ["name", "Name *", "text", 200],
    ["role", "Role", "text", 200],
    ["email", "Email", "email", 320],
    ["phone", "Phone", "tel", 50],
  ] as const;
  return (
    <>
      <div className="grid-2">
        {fields.map(([name, label, type, max]) => (
          <div className="field" key={name}>
            <label htmlFor={id(name)}>{label}</label>
            <input
              id={id(name)}
              name={name}
              type={type}
              maxLength={max}
              required={name === "name"}
              autoComplete="off"
              defaultValue={of?.[name] ?? ""}
            />
          </div>
        ))}
      </div>
      <div className="field">
        <label htmlFor={id("note")}>Note</label>
        <input id={id("note")} name="note" maxLength={1000} defaultValue={of?.note ?? ""} />
      </div>
    </>
  );
}

/** Everyone at the employer the user deals with, beside the main contact in the details. */
export function ContactsSection({ contacts, send, busy }: Props & { contacts: ContactOut[] }) {
  return (
    <Section title="Contacts" hint={contacts.length || "None"}>
      {contacts.length === 0 ? (
        <p className="small muted">Recruiters, interviewers, whoever referred you.</p>
      ) : null}
      <ul className="rows small">
        {contacts.map((c) => (
          <li key={c.id} className="stack stack--tight">
            <span>
              <strong>{c.name}</strong>
              {c.role ? `, ${c.role}` : ""}
            </span>
            {c.email || c.phone ? (
              <span className="row">
                {c.email ? <a href={`mailto:${c.email}`}>{c.email}</a> : null}
                {c.phone ? <a href={`tel:${c.phone.replace(/[^+\d]/g, "")}`}>{c.phone}</a> : null}
              </span>
            ) : null}
            {c.note ? <span className="description">{c.note}</span> : null}
            <details>
              <summary>
                Change<span className="visually-hidden"> {c.name}</span>
              </summary>
              <form
                className="form"
                onSubmit={(e: FormEvent<HTMLFormElement>) => {
                  e.preventDefault();
                  void send(`/contacts/${c.id}`, "PATCH", formValues(e.currentTarget));
                }}
              >
                <ContactFields of={c} />
                <span className="row">
                  <button className="button button--small" type="submit" disabled={busy}>
                    Save contact
                  </button>
                  <button
                    type="button"
                    className="button button--small button--secondary"
                    disabled={busy}
                    onClick={() => send(`/contacts/${c.id}`, "DELETE")}
                  >
                    Remove contact
                  </button>
                </span>
              </form>
            </details>
          </li>
        ))}
      </ul>
      <details>
        <summary>Add a contact</summary>
        <form
          className="form"
          onSubmit={async (e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const form = e.currentTarget;
            if (await send("/contacts", "POST", formValues(form))) form.reset();
          }}
        >
          <ContactFields />
          <button className="button button--small" type="submit" disabled={busy}>
            Add contact
          </button>
        </form>
      </details>
    </Section>
  );
}

/** What was offered, by when to answer, and what the user decided. */
export function OfferSection({
  offer,
  stage,
  send,
  busy,
}: Props & { offer: OfferOut | null; stage: string }) {
  const text = offer ? offerText(offer) : null;
  const date = (name: "received_on" | "respond_by" | "start_on", label: string) => (
    <div className="field">
      <label htmlFor={`o-${name}`}>{label}</label>
      <input id={`o-${name}`} name={name} type="date" defaultValue={offer?.[name] ?? ""} />
    </div>
  );
  return (
    <Section
      title="Offer"
      hint={offer ? DECISION_LABELS[offer.decision] : "None"}
      open={stage === "offer" || offer !== null}
    >
      {offer ? (
        <p>
          <strong>{text ?? "No amount written down"}</strong>
          <span className="small muted">
            {[
              "",
              DECISION_LABELS[offer.decision].toLowerCase(),
              offer.decided_on
                ? `on ${formatDate(offer.decided_on)}`
                : offer.respond_by && `answer by ${formatDate(offer.respond_by)}`,
              offer.start_on && `starts ${formatDate(offer.start_on)}`,
            ]
              .filter((part) => part !== null && part !== undefined)
              .join(", ")}
          </span>
        </p>
      ) : (
        <p className="small muted">
          Write down what you were offered and by when to answer. Your calendar shows the last day.
        </p>
      )}
      <details>
        <summary>{offer ? "Change the offer or your decision" : "Write down an offer"}</summary>
        <form
          className="form"
          onSubmit={(e: FormEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            void send("/offer", "PUT", { ...v, currency: v.currency?.toUpperCase() ?? null });
          }}
        >
          <div className="grid-2">
            <div className="field">
              <label htmlFor="o-amount">Pay offered</label>
              <input
                id="o-amount"
                name="amount"
                type="number"
                inputMode="decimal"
                min="0.01"
                max="999999999999.99"
                step="0.01"
                defaultValue={offer?.amount ?? ""}
              />
            </div>
            <div className="field">
              <label htmlFor="o-currency">Currency</label>
              <input
                id="o-currency"
                name="currency"
                placeholder="NGN"
                pattern="[A-Za-z]{3}"
                title="Three letters, like NGN or USD"
                maxLength={3}
                defaultValue={offer?.currency ?? "NGN"}
              />
            </div>
            <div className="field">
              <label htmlFor="o-period">Paid per</label>
              <select id="o-period" name="pay_period" defaultValue={offer?.pay_period ?? "month"}>
                {Object.entries(PERIOD_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="o-decision">Your decision</label>
              <select id="o-decision" name="decision" defaultValue={offer?.decision ?? "open"}>
                {Object.entries(DECISION_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            {date("received_on", "Received on")}
            {date("respond_by", "Answer by")}
            {date("start_on", "Start date")}
          </div>
          <div className="field">
            <label htmlFor="o-benefits">Benefits and conditions</label>
            <textarea
              id="o-benefits"
              name="benefits"
              rows={3}
              maxLength={5000}
              defaultValue={offer?.benefits ?? ""}
            />
          </div>
          <div className="field">
            <label htmlFor="o-notes">Notes on the offer</label>
            <textarea
              id="o-notes"
              name="notes"
              rows={2}
              maxLength={5000}
              defaultValue={offer?.notes ?? ""}
            />
          </div>
          <span className="row">
            <button className="button button--small" type="submit" disabled={busy}>
              Save offer
            </button>
            {offer ? (
              <button
                type="button"
                className="button button--small button--secondary"
                disabled={busy}
                onClick={() => {
                  if (window.confirm("Remove this offer?")) void send("/offer", "DELETE");
                }}
              >
                Remove offer
              </button>
            ) : null}
          </span>
        </form>
      </details>
    </Section>
  );
}
