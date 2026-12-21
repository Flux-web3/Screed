"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { ProfileRecord } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { fieldValue, inputText, KINDS, type KindSpec } from "@/lib/profile";

function RecordForm({
  spec,
  record,
  onDone,
  onCancel,
}: {
  spec: KindSpec;
  record: ProfileRecord | null;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const prefix = `${spec.kind}-${record?.id ?? "new"}`;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const body: Record<string, unknown> = {};
    for (const field of spec.fields) {
      const input = form.elements.namedItem(field.name) as HTMLInputElement | null;
      body[field.name] = fieldValue(field, data.get(field.name), Boolean(input?.checked));
    }
    setBusy(true);
    setError(null);
    try {
      if (record) {
        await api(`me/profile/${spec.kind}/${record.id}`, { method: "PUT", body });
      } else {
        await api(`me/profile/${spec.kind}`, { method: "POST", body });
      }
      onDone();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="card stack"
      onSubmit={submit}
      aria-label={`${record ? "Edit" : "Add"} ${spec.singular}`}
    >
      <div className="grid-2">
        {spec.fields.map((field) => {
          const id = `${prefix}-${field.name}`;
          const value = record?.data[field.name];
          if (field.type === "checkbox") {
            return (
              <label key={field.name} className="checks" htmlFor={id}>
                <input id={id} name={field.name} type="checkbox" defaultChecked={Boolean(value)} />{" "}
                {field.label}
              </label>
            );
          }
          const common = { id, name: field.name, required: field.required, maxLength: field.max };
          return (
            <div
              key={field.name}
              className="field"
              style={
                field.type === "textarea" || field.type === "lines"
                  ? { gridColumn: "1 / -1" }
                  : undefined
              }
            >
              <label htmlFor={id}>
                {field.label}
                {field.required ? " *" : ""}
              </label>
              {field.type === "textarea" || field.type === "lines" ? (
                <textarea
                  {...common}
                  rows={field.type === "lines" ? 4 : 3}
                  defaultValue={inputText(field, value)}
                />
              ) : field.type === "select" ? (
                <select id={id} name={field.name} defaultValue={inputText(field, value)}>
                  {field.options?.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  {...common}
                  type={field.type === "date" ? "date" : "text"}
                  defaultValue={inputText(field, value)}
                />
              )}
              {field.hint ? <span className="small muted">{field.hint}</span> : null}
            </div>
          );
        })}
      </div>
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="row">
        <button className="button" type="submit" disabled={busy}>
          {busy ? "Saving…" : "Save"}
        </button>
        <button className="button button--secondary" type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

/** List, add, edit and delete one kind of profile record. */
export function RecordEditor({
  kind,
  records,
}: {
  kind: KindSpec["kind"];
  records: ProfileRecord[];
}) {
  // Looked up here: the spec holds functions, which cannot cross the server/client boundary.
  const spec = KINDS.find((k) => k.kind === kind)!;
  const router = useRouter();
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function done() {
    setEditing(null);
    router.refresh();
  }

  async function remove(record: ProfileRecord) {
    if (!window.confirm(`Delete this ${spec.singular}?`)) return;
    try {
      await api(`me/profile/${spec.kind}/${record.id}`, { method: "DELETE" });
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }

  const titleField = spec.fields[0]?.name ?? "name";
  return (
    <section className="stack" aria-labelledby={`h-${spec.anchor}`} id={spec.anchor}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 id={`h-${spec.anchor}`} style={{ fontSize: "1.1rem", margin: 0 }}>
          {spec.title}
        </h2>
        {editing !== "new" ? (
          <button className="button button--small" type="button" onClick={() => setEditing("new")}>
            Add {spec.singular}
          </button>
        ) : null}
      </div>
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      {editing === "new" ? (
        <RecordForm spec={spec} record={null} onDone={done} onCancel={() => setEditing(null)} />
      ) : null}
      {records.length === 0 && editing !== "new" ? (
        <p className="small muted">Nothing added yet.</p>
      ) : null}
      <ul className="list-plain stack">
        {records.map((record) =>
          editing === record.id ? (
            <li key={record.id}>
              <RecordForm
                spec={spec}
                record={record}
                onDone={done}
                onCancel={() => setEditing(null)}
              />
            </li>
          ) : (
            <li key={record.id} className="card row" style={{ justifyContent: "space-between" }}>
              <div>
                <strong>{String(record.data[titleField] ?? "")}</strong>
                <div className="small muted">{spec.summary(record.data)}</div>
                {record.source === "resume" ? (
                  <span
                    className="tag small"
                    title="Added from an imported resume, after your review"
                  >
                    From resume
                  </span>
                ) : null}
              </div>
              <div className="row">
                <button
                  className="button button--small button--secondary"
                  type="button"
                  onClick={() => setEditing(record.id)}
                  aria-label={`Edit ${String(record.data[titleField] ?? spec.singular)}`}
                >
                  Edit
                </button>
                <button
                  className="button button--small button--danger"
                  type="button"
                  onClick={() => void remove(record)}
                  aria-label={`Delete ${String(record.data[titleField] ?? spec.singular)}`}
                >
                  Delete
                </button>
              </div>
            </li>
          ),
        )}
      </ul>
    </section>
  );
}
