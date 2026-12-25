"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import type { SupportContactOut } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { CONTACT_KINDS, moved, type ContactKind } from "@/lib/support";

type Fields = Pick<SupportContactOut, "kind" | "label" | "value" | "note" | "active">;

const fields = ({ kind, label, value, note, active }: SupportContactOut): Fields => ({
  kind,
  label,
  value,
  note,
  active,
});

/** The owner's list. The API checks every value and makes the links. */
export function SupportContactsEditor({ contacts }: { contacts: SupportContactOut[] }) {
  const router = useRouter();
  const [items, setItems] = useState(contacts);
  const [editing, setEditing] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const status = useRef<HTMLParagraphElement>(null);

  async function run(work: () => Promise<SupportContactOut[]>, done: string): Promise<boolean> {
    setBusy(true);
    setMessage(null);
    try {
      setItems(await work());
      setMessage({ text: done });
      router.refresh();
      return true;
    } catch (caught) {
      setMessage({ text: errorMessage(caught), error: true });
      return false;
    } finally {
      setBusy(false);
    }
  }

  const change = (id: string, body: Fields, done: string) =>
    run(async () => {
      const saved = await api<SupportContactOut>(`owner/contacts/${id}`, { method: "PUT", body });
      return items.map((item) => (item.id === id ? saved : item));
    }, done);

  const move = (item: SupportContactOut, by: -1 | 1) =>
    run(
      () =>
        api<SupportContactOut[]>("owner/contacts/order", {
          method: "PUT",
          body: {
            ids: moved(
              items.map((i) => i.id),
              item.id,
              by,
            ),
          },
        }),
      `“${item.label}” moved ${by < 0 ? "up" : "down"}.`,
    );

  const close = () => {
    setEditing(null);
    status.current?.focus();
  };

  const remove = async (item: SupportContactOut) => {
    if (!window.confirm(`Delete “${item.label}”?`)) return;
    await run(async () => {
      await api(`owner/contacts/${item.id}`, { method: "DELETE" });
      return items.filter((i) => i.id !== item.id);
    }, `“${item.label}” is deleted.`);
    status.current?.focus();
  };

  return (
    <div className="stack">
      <p
        ref={status}
        tabIndex={-1}
        role={message?.error ? "alert" : "status"}
        className={message?.error ? "error-text" : "muted"}
      >
        {message?.text}
      </p>
      {items.length ? (
        <ul className="list-plain stack">
          {items.map((item, index) => (
            <li key={item.id} className="panel stack stack--tight" aria-label={item.label}>
              {editing === item.id ? (
                <ContactForm
                  start={fields(item)}
                  busy={busy}
                  submit="Save"
                  cancel={close}
                  save={async (body) => {
                    if (await change(item.id, body, `“${body.label}” is saved.`)) close();
                  }}
                />
              ) : (
                <>
                  <div className="row row--between">
                    <h2>{item.label}</h2>
                    <label className="check">
                      <input
                        type="checkbox"
                        role="switch"
                        checked={item.active}
                        disabled={busy}
                        onChange={(event) => {
                          const active = event.target.checked;
                          void change(
                            item.id,
                            { ...fields(item), active },
                            `“${item.label}” is ${active ? "on the Support page" : "off"}.`,
                          );
                        }}
                      />
                      Shown <span className="visually-hidden">{item.label}</span>
                    </label>
                  </div>
                  <p className="small support-value">
                    {CONTACT_KINDS[item.kind].name}: {item.value}
                  </p>
                  {item.note ? <p className="small muted">{item.note}</p> : null}
                  <div className="row">
                    <Act name="Edit" of={item} off={busy} press={() => setEditing(item.id)} />
                    <Act
                      name="Move up"
                      of={item}
                      off={busy || index === 0}
                      press={() => move(item, -1)}
                    />
                    <Act
                      name="Move down"
                      of={item}
                      off={busy || index === items.length - 1}
                      press={() => move(item, 1)}
                    />
                    <Act name="Delete" of={item} off={busy} press={() => remove(item)} />
                  </div>
                </>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="notice">No contact yet. The Support page says so until you add one.</p>
      )}
      {editing === "new" ? (
        <section className="panel" aria-label="New contact">
          <ContactForm
            start={{ kind: "email", label: "", value: "", note: null, active: true }}
            busy={busy}
            submit="Add contact"
            cancel={close}
            save={async (body) => {
              const added = await run(
                async () => [
                  ...items,
                  await api<SupportContactOut>("owner/contacts", { method: "POST", body }),
                ],
                `“${body.label}” is added.`,
              );
              if (added) close();
            }}
          />
        </section>
      ) : (
        <div>
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() => setEditing("new")}
          >
            Add a contact
          </button>
        </div>
      )}
    </div>
  );
}

function Act({
  name,
  of,
  off,
  press,
}: {
  name: string;
  of: SupportContactOut;
  off: boolean;
  press: () => unknown;
}) {
  return (
    <button
      type="button"
      className="button button--secondary button--small"
      disabled={off}
      onClick={() => void press()}
    >
      {name}
      <span className="visually-hidden"> {of.label}</span>
    </button>
  );
}

function ContactForm({
  start,
  busy,
  submit,
  save,
  cancel,
}: {
  start: Fields;
  busy: boolean;
  submit: string;
  save: (body: Fields) => Promise<void>;
  cancel: () => void;
}) {
  const [kind, setKind] = useState<ContactKind>(start.kind);
  const about = CONTACT_KINDS[kind];
  const send = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const text = (name: string) => String(data.get(name) ?? "").trim();
    void save({
      kind,
      label: text("label"),
      value: text("value"),
      note: text("note") || null,
      active: data.get("active") === "on",
    });
  };
  return (
    <form className="stack" onSubmit={send}>
      <div className="field">
        <label htmlFor="c-kind">Type</label>
        <select
          id="c-kind"
          autoFocus
          value={kind}
          onChange={(event) => setKind(event.target.value as ContactKind)}
        >
          {Object.entries(CONTACT_KINDS).map(([key, { name }]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor="c-label">Name on the Support page</label>
        <input id="c-label" name="label" required maxLength={80} defaultValue={start.label} />
      </div>
      <div className="field">
        <label htmlFor="c-value">{about.field}</label>
        <input
          id="c-value"
          name="value"
          type="text"
          inputMode={about.type}
          required
          maxLength={500}
          defaultValue={start.value}
          aria-describedby="c-value-hint"
          autoCapitalize="none"
        />
        <span id="c-value-hint" className="hint">
          For example {about.example}
        </span>
      </div>
      <div className="field">
        <label htmlFor="c-note">Note (optional)</label>
        <input
          id="c-note"
          name="note"
          maxLength={200}
          defaultValue={start.note ?? ""}
          aria-describedby="c-note-hint"
        />
        <span id="c-note-hint" className="hint">
          For example the hours when someone answers
        </span>
      </div>
      <label className="check">
        <input type="checkbox" name="active" defaultChecked={start.active} />
        Show on the Support page
      </label>
      <div className="row">
        <button className="button" type="submit" disabled={busy}>
          {submit}
        </button>
        <button className="button button--secondary" type="button" onClick={cancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
