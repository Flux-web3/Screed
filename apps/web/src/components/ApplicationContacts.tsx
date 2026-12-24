"use client";

import { useState, type FormEvent } from "react";

import type { ApplicationDetail, ContactOut } from "@/lib/api/types";
import { CONTACT_ROLE_LABELS } from "@/lib/applications";

import { ContactFields } from "./ContactFields";
import { Section, formValues, type Send } from "./application-kit";

export const contactName = (c: ContactOut) => c.name ?? c.email ?? c.phone ?? "Contact";

/** One of this application's contacts, for a form. Nothing when there are none. */
export function ContactChoice({
  id,
  app,
  value,
  label = "With",
  none = "Nobody in particular",
}: {
  id: string;
  app: ApplicationDetail;
  value?: string | null;
  label?: string;
  none?: string;
}) {
  if (!app.contacts.length) return null;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} name="contact_id" defaultValue={value ?? ""}>
        <option value="">{none}</option>
        {app.contacts.map((c) => (
          <option key={c.id} value={c.id}>
            {contactName(c)}
          </option>
        ))}
      </select>
    </div>
  );
}

function Contact({ contact, send, busy }: { contact: ContactOut; send: Send; busy: boolean }) {
  const [open, setOpen] = useState(false);
  const name = contactName(contact);
  return (
    <li className="stack stack--tight">
      <div>
        <strong>{name}</strong>{" "}
        <span className="small muted">{CONTACT_ROLE_LABELS[contact.role]}</span>
      </div>
      {contact.name && contact.email ? (
        <a className="small" href={`mailto:${contact.email}`}>
          {contact.email}
        </a>
      ) : null}
      {contact.phone && name !== contact.phone ? (
        <a className="small" href={`tel:${contact.phone.replace(/[^\d+]/g, "")}`}>
          {contact.phone}
        </a>
      ) : null}
      {contact.note ? <span className="small description">{contact.note}</span> : null}
      <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>
          Edit<span className="visually-hidden"> {name}</span>
        </summary>
        {open ? (
          <form
            className="form"
            aria-label={`Edit ${name}`}
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const body = formValues(e.currentTarget);
              if (await send(`/contacts/${contact.id}`, "PATCH", body)) setOpen(false);
            }}
          >
            <ContactFields id={`k-${contact.id}`} contact={contact} />
            <span className="row">
              <button className="button button--small" type="submit" disabled={busy}>
                Save contact
              </button>
              <button
                type="button"
                className="button button--small button--danger"
                disabled={busy}
                onClick={() => {
                  if (window.confirm(`Delete ${name}? Their details are removed for good.`))
                    void send(`/contacts/${contact.id}`, "DELETE");
                }}
              >
                Delete contact
              </button>
            </span>
          </form>
        ) : null}
      </details>
    </li>
  );
}

/** The people at the employer or agency. Only the user sees them. */
export function ApplicationContacts({
  app,
  send,
  busy,
}: {
  app: ApplicationDetail;
  send: Send;
  busy: boolean;
}) {
  const [adding, setAdding] = useState(false);
  return (
    <Section title="Contacts">
      {app.contacts.length ? (
        <ul className="rows">
          {app.contacts.map((c) => (
            <Contact key={c.id} contact={c} send={send} busy={busy} />
          ))}
        </ul>
      ) : (
        <p className="small muted">Nobody yet. Add the recruiter or anyone who writes to you.</p>
      )}
      <details open={adding} onToggle={(e) => setAdding(e.currentTarget.open)}>
        <summary>Add a contact</summary>
        {adding ? (
          <form
            className="form"
            aria-label="Add a contact"
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              if (await send("/contacts", "POST", formValues(e.currentTarget))) setAdding(false);
            }}
          >
            <ContactFields id="k" />
            <button className="button button--small" type="submit" disabled={busy}>
              Add contact
            </button>
          </form>
        ) : null}
      </details>
    </Section>
  );
}
