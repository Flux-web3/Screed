import type { DocContent } from "@/lib/api/types";

const shown = <T extends { included?: boolean | null }>(items: T[] | undefined | null): T[] =>
  (items ?? []).filter((item) => item.included !== false);

/**
 * The document as it reads: what is included, in order. The download is laid out
 * by the API, so page breaks and spacing can differ.
 */
export function DocPreview({ content, letter }: { content: DocContent; letter: boolean }) {
  const { header } = content;
  const sections = shown(content.sections)
    .map((section) => ({
      ...section,
      entries: shown(section.entries)
        .map((entry) => ({ ...entry, lines: shown(entry.lines).filter((l) => l.text.trim()) }))
        .filter((entry) => entry.heading || entry.lines.length),
    }))
    .filter((section) => section.entries.length);
  return (
    <div className="paper" role="region" aria-label="Preview" tabIndex={0}>
      <p className="paper__name">{header.name || "Your name"}</p>
      {header.headline ? <p>{header.headline}</p> : null}
      {(header.links ?? []).filter(Boolean).map((link) => (
        <p key={link} className="paper__link">
          {link}
        </p>
      ))}
      {sections.map((section, i) => (
        <div key={section.key + i} className="paper__section">
          {letter ? null : <p className="paper__title">{section.title}</p>}
          {section.entries.map((entry) => (
            <div key={entry.id}>
              {entry.heading ? (
                <p className="paper__entry">
                  <b>{entry.heading}</b>
                  {entry.meta ? <span>{entry.meta}</span> : null}
                </p>
              ) : null}
              {letter || entry.lines.length === 1 ? (
                entry.lines.map((line) => <p key={line.id}>{line.text}</p>)
              ) : (
                <ul>
                  {entry.lines.map((line) => (
                    <li key={line.id}>{line.text}</li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      ))}
      {letter && header.name ? (
        <div className="paper__section">
          <p>Yours sincerely,</p>
          <p>{header.name}</p>
        </div>
      ) : null}
    </div>
  );
}
