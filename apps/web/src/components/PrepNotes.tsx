"use client";
/** What the user brings to the interview: points to make, questions to ask, and research
 *  with its source. Suggestions are only offered; nothing is kept until the user keeps it. */
import type { FormEvent } from "react";

import type { PrepNote, PrepPlanDetail } from "@/lib/api/types";
import { formatDate } from "@/lib/format";
import { EVIDENCE_LABELS, NOTE_KINDS } from "@/lib/prep";

import { Reveal, formValues } from "./application-kit";

type Call = (
  path: string,
  init: { method: string; body?: unknown },
  done?: string,
) => Promise<unknown>;
type Kind = PrepNote["kind"];

const today = () => new Date().toISOString().slice(0, 10);

function Fields({ id, kind, note }: { id: string; kind: Kind; note?: PrepNote }) {
  return (
    <>
      <div className="field">
        <label htmlFor={`${id}-text`}>{NOTE_KINDS[kind].field}</label>
        <textarea
          id={`${id}-text`}
          name="text"
          rows={2}
          required
          maxLength={2000}
          defaultValue={note?.text ?? ""}
        />
      </div>
      {kind === "research" ? (
        <div className="grid-2">
          <div className="field">
            <label htmlFor={`${id}-source`}>Where you found it</label>
            <input
              id={`${id}-source`}
              name="source_name"
              maxLength={200}
              defaultValue={note?.source_name ?? ""}
              aria-describedby={`${id}-source-hint`}
            />
            <span className="hint" id={`${id}-source-hint`}>
              A name or a link is needed
            </span>
          </div>
          <div className="field">
            <label htmlFor={`${id}-url`}>Link</label>
            <input
              id={`${id}-url`}
              name="source_url"
              type="url"
              maxLength={2083}
              defaultValue={note?.source_url ?? ""}
            />
          </div>
          <div className="field">
            <label htmlFor={`${id}-on`}>Day you found it</label>
            <input
              id={`${id}-on`}
              name="found_on"
              type="date"
              required
              defaultValue={note?.found_on ?? today()}
            />
          </div>
        </div>
      ) : null}
    </>
  );
}

function Kept({
  note,
  base,
  call,
  busy,
}: {
  note: PrepNote;
  base: string;
  call: Call;
  busy: boolean;
}) {
  const what = note.text.slice(0, 60);
  return (
    <li className="stack stack--tight">
      <span className="description">{note.text}</span>
      {note.kind === "research" ? (
        <span className="small muted">
          {note.source_url ? (
            <a href={note.source_url} target="_blank" rel="noopener noreferrer nofollow">
              {note.source_name ?? new URL(note.source_url).hostname}
              <span className="visually-hidden"> (opens in a new tab)</span>
            </a>
          ) : (
            note.source_name
          )}
          , {formatDate(note.found_on)}
        </span>
      ) : null}
      {note.evidence.length ? (
        <span className="small muted">
          {note.evidence.map((e) => `${EVIDENCE_LABELS[e.kind] ?? e.kind}: ${e.label}`).join("; ")}
        </span>
      ) : null}
      <Reveal
        label={
          <>
            Edit<span className="visually-hidden"> {what}</span>
          </>
        }
      >
        {(close) => (
          <form
            className="form"
            aria-label={`Edit ${what}`}
            onSubmit={async (e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              const body = formValues(e.currentTarget);
              const init = { method: "PATCH", body };
              if ((await call(`${base}/notes/${note.id}`, init, "Saved.")) !== null) close();
            }}
          >
            <Fields id={`pn-${note.id}`} kind={note.kind} note={note} />
            <span className="row">
              <button className="button button--small" type="submit" disabled={busy}>
                Save
              </button>
              <button
                type="button"
                className="button button--small button--danger"
                disabled={busy}
                onClick={() =>
                  void call(`${base}/notes/${note.id}`, { method: "DELETE" }, "Deleted.")
                }
              >
                Delete
              </button>
            </span>
          </form>
        )}
      </Reveal>
    </li>
  );
}

export function PrepNotes({
  plan,
  call,
  busy,
}: {
  plan: PrepPlanDetail;
  call: Call;
  busy: boolean;
}) {
  const base = `me/prep/plans/${plan.id}`;
  const add = (body: unknown, done: string) =>
    call(`${base}/notes`, { method: "POST", body }, done);
  return (
    <section className="panel" aria-labelledby="h-bring">
      <h2 id="h-bring">What to say and ask</h2>
      {(Object.keys(NOTE_KINDS) as Kind[]).map((kind) => {
        const kept = plan.entries.filter((e) => e.kind === kind);
        const offered = plan.suggestions.filter((s) => s.kind === kind);
        const words = NOTE_KINDS[kind];
        return (
          <section key={kind} aria-labelledby={`h-${kind}`} className="stack stack--tight">
            <h3 id={`h-${kind}`}>{words.title}</h3>
            {kept.length ? (
              <ul className="rows" aria-label={words.title}>
                {kept.map((note) => (
                  <Kept key={note.id} note={note} base={base} call={call} busy={busy} />
                ))}
              </ul>
            ) : (
              <p className="small muted">{words.empty}</p>
            )}
            {offered.length ? (
              <Reveal label={`Suggestions (${offered.length})`}>
                {() => (
                  <ul className="rows small" aria-label={`Suggestions: ${words.title}`}>
                    {offered.map((s) => (
                      <li key={s.text} className="item">
                        <span className="item__main">
                          {s.text}
                          <span className="muted">
                            {s.evidence
                              .map((e) => `${EVIDENCE_LABELS[e.kind] ?? e.kind}: ${e.label}`)
                              .join("; ")}
                          </span>
                        </span>
                        <button
                          type="button"
                          className="button button--small button--secondary"
                          disabled={busy}
                          onClick={() => void add({ kind, text: s.text }, "Kept.")}
                        >
                          Keep<span className="visually-hidden"> {s.text.slice(0, 60)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Reveal>
            ) : null}
            <Reveal label={words.add}>
              {(close) => (
                <form
                  className="form"
                  aria-label={words.add}
                  onSubmit={async (e: FormEvent<HTMLFormElement>) => {
                    e.preventDefault();
                    const body = { kind, ...formValues(e.currentTarget) };
                    if ((await add(body, "Saved.")) !== null) close();
                  }}
                >
                  <Fields id={`new-${kind}`} kind={kind} />
                  <button className="button button--small" type="submit" disabled={busy}>
                    Save
                  </button>
                </form>
              )}
            </Reveal>
          </section>
        );
      })}
    </section>
  );
}
