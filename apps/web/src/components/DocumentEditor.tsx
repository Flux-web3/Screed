"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import type { CareerDocumentDetail, DocAnalysis, DocContent, DocLine } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import {
  ANALYSIS_ORDER,
  KIND_LABELS,
  downloadHref,
  lineOrigin,
  move,
  toInput,
} from "@/lib/documents";

let counter = 0;
const newId = () => `new-${++counter}`;

/**
 * A tailored resume or cover letter. Every line shows where it came from;
 * saving makes a new version and never changes earlier ones. With `readOnly`,
 * shows an earlier version without editing controls.
 */
export function DocumentEditor({
  doc,
  readOnly = false,
}: {
  doc: CareerDocumentDetail;
  readOnly?: boolean;
}) {
  const router = useRouter();
  const [content, setContent] = useState<DocContent>(doc.current.content);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [analysis, setAnalysis] = useState<DocAnalysis | null>(null);

  const claimsByLine = new Map<string, string[]>();
  for (const c of doc.claims) {
    claimsByLine.set(c.line_id, [...(claimsByLine.get(c.line_id) ?? []), c.message]);
  }
  const base = `me/documents/${doc.id}`;
  const letter = doc.kind === "cover_letter";

  function update(mutator: (draft: DocContent) => void) {
    const draft = structuredClone(content);
    mutator(draft);
    setContent(draft);
    setDirty(true);
    setStatus(null);
  }

  async function run<T>(fn: () => Promise<T>, done: string): Promise<T | null> {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      const result = await fn();
      setStatus(done);
      return result;
    } catch (caught) {
      setError(errorMessage(caught));
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    const saved = await run(
      () =>
        api<CareerDocumentDetail>(`${base}/versions`, {
          method: "POST",
          body: { content: toInput(content), note: note.trim() || null },
        }),
      "Saved as a new version.",
    );
    if (saved) {
      setContent(saved.current.content);
      setDirty(false);
      setNote("");
      setAnalysis(null);
      router.refresh();
    }
  }

  async function regenerate() {
    const saved = await run(
      () => api<CareerDocumentDetail>(`${base}/regenerate`, { method: "POST" }),
      "Rebuilt from your current profile as a new version.",
    );
    if (saved) {
      setContent(saved.current.content);
      setDirty(false);
      setAnalysis(null);
      router.refresh();
    }
  }

  async function compare() {
    const result = await run(
      () => api<DocAnalysis>(`${base}/analysis?version_id=${doc.current.id}`),
      "Comparison updated.",
    );
    if (result) setAnalysis(result);
  }

  async function setArchived(archived: boolean) {
    if (
      await run(
        () => api(base, { method: "PATCH", body: { status: archived ? "archived" : "active" } }),
        archived ? "Document archived." : "Document restored.",
      )
    )
      router.refresh();
  }

  async function remove() {
    if (!window.confirm("Delete this document and all its versions?")) return;
    if (await run(() => api(base, { method: "DELETE" }).then(() => true), "Deleted."))
      router.push("/documents");
  }

  const targetText = doc.job_title
    ? `${doc.job_title}${doc.company_name ? ` · ${doc.company_name}` : ""}`
    : "General (no job selected)";
  const outdated = doc.profile_version_now > doc.current.profile_version;

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="stack" style={{ gap: 6 }}>
        <p className="small muted" style={{ margin: 0 }}>
          <Link href="/documents">Documents</Link> · {KIND_LABELS[doc.kind]}
        </p>
        <h1 style={{ margin: 0 }}>{doc.title}</h1>
        <p style={{ margin: 0 }}>For: {targetText}</p>
        <p className="small muted" style={{ margin: 0 }}>
          Version {doc.current.number} ·{" "}
          {doc.current.origin === "generated" ? "built from your profile" : "edited by you"}
          {doc.current.note ? ` · “${doc.current.note}”` : ""}
          {doc.current.submitted ? " · recorded as submitted" : ""}
          {doc.status === "archived" ? " · archived" : ""}
        </p>
        <p className="small muted" style={{ margin: 0 }}>
          {doc.generator_note}
        </p>
        {readOnly && (
          <p className="notice">
            This is an earlier version and cannot be changed.{" "}
            <Link href={`/documents/${doc.id}`}>Open the latest version</Link>.
          </p>
        )}
        {!readOnly && outdated && (
          <p className="notice">
            Your profile has changed since this version was built. Rebuild it to pick up the
            changes; this version stays in the history.
          </p>
        )}
      </div>

      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        <a className="button button--secondary" href={downloadHref(doc.id, doc.current.id, "pdf")}>
          Download PDF
        </a>
        <a className="button button--secondary" href={downloadHref(doc.id, doc.current.id, "docx")}>
          Download Word (DOCX)
        </a>
        {dirty && <span className="small muted">Downloads use the last saved version.</span>}
      </div>

      {error && (
        <p role="alert" className="notice notice--error">
          {error}
        </p>
      )}
      {status && (
        <p role="status" className="notice notice--success">
          {status}
        </p>
      )}

      {doc.claims.length > 0 && (
        <section className="card stack" aria-labelledby="h-claims" style={{ gap: 6 }}>
          <h2 id="h-claims" style={{ fontSize: "1.05rem", margin: 0 }}>
            Check before you send
          </h2>
          <p className="small muted" style={{ margin: 0 }}>
            These lines say something your profile does not record. Keep them only if they are
            accurate.
          </p>
          <ul aria-label="Lines to check">
            {doc.claims.map((c, i) => (
              <li key={i}>{c.message}</li>
            ))}
          </ul>
        </section>
      )}

      {doc.suggestions.length > 0 && (
        <section className="card stack" aria-labelledby="h-suggest" style={{ gap: 6 }}>
          <h2 id="h-suggest" style={{ fontSize: "1.05rem", margin: 0 }}>
            Suggestions
          </h2>
          <p className="small muted" style={{ margin: 0 }}>
            From fixed rules, not AI. They point at changes and never add facts.
          </p>
          <ul aria-label="Suggestions">
            {doc.suggestions.map((s, i) => (
              <li key={i}>{s.message}</li>
            ))}
          </ul>
        </section>
      )}

      <section className="stack" aria-labelledby="h-content" style={{ gap: 12 }}>
        <h2 id="h-content" style={{ fontSize: "1.1rem", margin: 0 }}>
          {letter ? "Letter" : "Resume"} content
        </h2>
        <fieldset className="card stack" style={{ gap: 8 }} disabled={readOnly || busy}>
          <legend>Header</legend>
          <label className="stack" style={{ gap: 2 }}>
            <span>Name</span>
            <input
              value={content.header.name ?? ""}
              maxLength={120}
              onChange={(e) => update((d) => void (d.header.name = e.target.value))}
            />
          </label>
          <label className="stack" style={{ gap: 2 }}>
            <span>Headline</span>
            <input
              value={content.header.headline ?? ""}
              maxLength={200}
              onChange={(e) => update((d) => void (d.header.headline = e.target.value))}
            />
          </label>
          <label className="stack" style={{ gap: 2 }}>
            <span>Links (one per line, up to four)</span>
            <textarea
              rows={2}
              value={(content.header.links ?? []).join("\n")}
              onChange={(e) =>
                update((d) => void (d.header.links = e.target.value.split("\n").slice(0, 4)))
              }
            />
          </label>
        </fieldset>

        {content.sections.map((section, si) => (
          <fieldset
            key={section.key + si}
            className="card stack"
            style={{ gap: 8, borderStyle: section.included === false ? "dashed" : undefined }}
            disabled={readOnly || busy}
          >
            <legend>
              {section.title}
              {section.included === false ? " (hidden)" : ""}
            </legend>
            <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <label className="row" style={{ gap: 6, alignItems: "center" }}>
                <input
                  type="checkbox"
                  checked={section.included !== false}
                  onChange={(e) =>
                    update((d) => void (d.sections[si]!.included = e.target.checked))
                  }
                />
                Include {section.title}
              </label>
              {!letter && (
                <>
                  <button
                    type="button"
                    className="button button--secondary button--small"
                    aria-label={`Move ${section.title} up`}
                    disabled={si === 0}
                    onClick={() => update((d) => void (d.sections = move(d.sections, si, -1)))}
                  >
                    Up
                  </button>
                  <button
                    type="button"
                    className="button button--secondary button--small"
                    aria-label={`Move ${section.title} down`}
                    disabled={si === content.sections.length - 1}
                    onClick={() => update((d) => void (d.sections = move(d.sections, si, 1)))}
                  >
                    Down
                  </button>
                </>
              )}
            </div>
            {(section.entries ?? []).length === 0 && (
              <p className="small muted" style={{ margin: 0 }}>
                Nothing in your profile for this section yet.{" "}
                <Link href="/profile">Add it to your profile</Link> and rebuild.
              </p>
            )}
            {(section.entries ?? []).map((entryItem, ei) => (
              <div key={entryItem.id} className="stack" style={{ gap: 6 }}>
                {(entryItem.heading || entryItem.source) && (
                  <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                    <label className="row" style={{ gap: 6, alignItems: "center" }}>
                      <input
                        type="checkbox"
                        checked={entryItem.included !== false}
                        onChange={(e) =>
                          update(
                            (d) => void (d.sections[si]!.entries![ei]!.included = e.target.checked),
                          )
                        }
                      />
                      <span className="visually-hidden">Include </span>
                      <strong>{entryItem.heading}</strong>
                    </label>
                    {entryItem.meta && <span className="small muted">{entryItem.meta}</span>}
                  </div>
                )}
                <ul className="stack" style={{ gap: 6, listStyle: "none", padding: 0 }}>
                  {(entryItem.lines ?? []).map((ln: DocLine, li) => {
                    const origin = lineOrigin(ln);
                    const flags = claimsByLine.get(ln.id) ?? [];
                    const label = `${section.title}${entryItem.heading ? `, ${entryItem.heading}` : ""}, line ${li + 1}`;
                    return (
                      <li key={ln.id} className="stack" style={{ gap: 2 }}>
                        <div className="row" style={{ gap: 6, alignItems: "flex-start" }}>
                          <input
                            type="checkbox"
                            aria-label={`Include ${label}`}
                            checked={ln.included !== false}
                            onChange={(e) =>
                              update(
                                (d) =>
                                  void (d.sections[si]!.entries![ei]!.lines![li]!.included =
                                    e.target.checked),
                              )
                            }
                          />
                          <textarea
                            aria-label={label}
                            rows={Math.min(4, Math.max(1, Math.ceil(ln.text.length / 90)))}
                            maxLength={600}
                            style={{ flex: 1 }}
                            value={ln.text}
                            readOnly={readOnly}
                            onChange={(e) =>
                              update(
                                (d) =>
                                  void (d.sections[si]!.entries![ei]!.lines![li]!.text =
                                    e.target.value),
                              )
                            }
                          />
                          {!readOnly && (
                            <button
                              type="button"
                              className="button button--secondary button--small"
                              aria-label={`Remove ${label}`}
                              onClick={() =>
                                update((d) => {
                                  d.sections[si]!.entries![ei]!.lines!.splice(li, 1);
                                })
                              }
                            >
                              Remove
                            </button>
                          )}
                        </div>
                        <span
                          className={`small ${origin.tone === "user" || origin.tone === "warn" ? "" : "muted"}`}
                          data-origin={origin.tone}
                        >
                          {origin.label}
                          {origin.tone === "edited" && ln.original ? (
                            <> · original: “{ln.original}”</>
                          ) : null}
                        </span>
                        {flags.map((f, fi) => (
                          <span key={fi} className="small notice">
                            {f}
                          </span>
                        ))}
                      </li>
                    );
                  })}
                </ul>
                {!readOnly && (
                  <button
                    type="button"
                    className="button button--secondary button--small"
                    style={{ alignSelf: "flex-start" }}
                    onClick={() =>
                      update((d) => {
                        d.sections[si]!.entries![ei]!.lines!.push({
                          id: newId(),
                          text: "",
                          included: true,
                          source: null,
                          original: null,
                          placeholder: false,
                        });
                      })
                    }
                  >
                    Add a line
                    {entryItem.heading ? ` to ${entryItem.heading}` : ` to ${section.title}`}
                  </button>
                )}
              </div>
            ))}
          </fieldset>
        ))}
      </section>

      {!readOnly && (
        <div className="card stack" style={{ gap: 8 }}>
          <label className="stack" style={{ gap: 2 }}>
            <span>Version note (optional)</span>
            <input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="button"
              disabled={busy || !dirty}
              onClick={() => void save()}
            >
              Save as new version
            </button>
            <button
              type="button"
              className="button button--secondary"
              disabled={busy}
              onClick={() => void regenerate()}
            >
              Rebuild from profile
            </button>
          </div>
          <p className="small muted" style={{ margin: 0 }}>
            Saving keeps every earlier version. Lines you add are labelled “supplied by you”.
          </p>
        </div>
      )}

      {doc.job_title && (
        <section className="stack" aria-labelledby="h-analysis" style={{ gap: 8 }}>
          <h2 id="h-analysis" style={{ fontSize: "1.1rem", margin: 0 }}>
            Compared with the job
          </h2>
          {!analysis ? (
            <button
              type="button"
              className="button button--secondary"
              style={{ alignSelf: "flex-start" }}
              disabled={busy}
              onClick={() => void compare()}
            >
              Compare this version with the job
            </button>
          ) : !analysis.available ? (
            <p className="small muted">{analysis.message}</p>
          ) : (
            <div className="stack" style={{ gap: 8 }}>
              <p className="small muted" style={{ margin: 0 }}>
                {analysis.note}
              </p>
              {ANALYSIS_ORDER.map((category) => {
                const items = [...analysis.skills, ...analysis.requirements].filter(
                  (i) => i.category === category,
                );
                if (!items.length) return null;
                return (
                  <div key={category} className="card stack" style={{ gap: 4 }}>
                    <h3 style={{ fontSize: "1rem", margin: 0 }}>
                      {analysis.labels[category]} ({items.length})
                    </h3>
                    <ul aria-label={analysis.labels[category]}>
                      {items.map((i, n) => (
                        <li key={n}>
                          {String(i.requirement)}
                          {i.detail ? (
                            <span className="small muted"> · {String(i.detail)}</span>
                          ) : null}
                          {Array.isArray(i.evidence) && i.evidence.length > 0 && (
                            <span className="small muted">
                              {" "}
                              · evidence:{" "}
                              {(i.evidence as { label: string }[]).map((e) => e.label).join(", ")}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                );
              })}
              {analysis.experience_to_strengthen.length > 0 && (
                <div className="card stack" style={{ gap: 4 }}>
                  <h3 style={{ fontSize: "1rem", margin: 0 }}>Experience to explain better</h3>
                  <ul>
                    {analysis.experience_to_strengthen.map((x, n) => (
                      <li key={n}>
                        {(x.record as { label: string }).label}: {String(x.reason)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {analysis.sections_to_review.length > 0 && (
                <div className="card stack" style={{ gap: 4 }}>
                  <h3 style={{ fontSize: "1rem", margin: 0 }}>Sections to review</h3>
                  <ul>
                    {analysis.sections_to_review.map((x, n) => (
                      <li key={n}>{String(x.reason)}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </section>
      )}

      <section className="stack" aria-labelledby="h-compare" style={{ gap: 6 }}>
        <h2 id="h-compare" style={{ fontSize: "1.1rem", margin: 0 }}>
          Changes from your profile
        </h2>
        {doc.comparison.edited.length +
          doc.comparison.added.length +
          doc.comparison.excluded.length +
          doc.comparison.removed.length +
          doc.comparison.hidden_sections.length ===
        0 ? (
          <p className="small muted">This version uses your profile wording unchanged.</p>
        ) : (
          <ul aria-label="Changes from your profile">
            {doc.comparison.edited.length > 0 && (
              <li>{doc.comparison.edited.length} line(s) reworded by you</li>
            )}
            {doc.comparison.added.length > 0 && (
              <li>{doc.comparison.added.length} line(s) added by you</li>
            )}
            {doc.comparison.excluded.length > 0 && (
              <li>{doc.comparison.excluded.length} line(s) left out</li>
            )}
            {doc.comparison.removed.length > 0 && (
              <li>{doc.comparison.removed.length} line(s) removed</li>
            )}
            {doc.comparison.hidden_sections.length > 0 && (
              <li>Hidden sections: {doc.comparison.hidden_sections.join(", ")}</li>
            )}
          </ul>
        )}
      </section>

      <section className="stack" aria-labelledby="h-versions" style={{ gap: 6 }}>
        <h2 id="h-versions" style={{ fontSize: "1.1rem", margin: 0 }}>
          Version history
        </h2>
        <ol aria-label="Versions" className="stack" style={{ gap: 4 }}>
          {doc.versions.map((v) => (
            <li key={v.id}>
              <Link href={`/documents/${doc.id}/versions/${v.id}`}>Version {v.number}</Link> ·{" "}
              {v.origin === "generated" ? "built from profile" : "edited"}
              {v.note ? ` · “${v.note}”` : ""}
              {v.submitted ? " · submitted" : ""}
              {v.id === doc.current.id ? " · shown" : ""}
            </li>
          ))}
        </ol>
      </section>

      {!readOnly && (
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className="button button--secondary"
            disabled={busy}
            onClick={() => void setArchived(doc.status !== "archived")}
          >
            {doc.status === "archived" ? "Restore document" : "Archive document"}
          </button>
          <button
            type="button"
            className="button button--danger"
            disabled={busy}
            onClick={() => void remove()}
          >
            Delete document
          </button>
        </div>
      )}
    </div>
  );
}
