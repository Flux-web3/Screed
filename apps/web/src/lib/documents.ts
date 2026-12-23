import type { DocContent, DocLine } from "@/lib/api/types";

export const KIND_LABELS: Record<string, string> = {
  resume: "Resume",
  cover_letter: "Cover letter",
};

export const SOURCE_LABELS: Record<string, string> = {
  experience: "From your experience",
  project: "From your projects",
  education: "From your education",
  certification: "From your certifications",
  skill: "From your confirmed skills",
  language: "From your languages",
  profile: "From your profile",
  template: "Standard wording",
};

/** Where a line came from, in words. Lines without a source were written by the user. */
export function lineOrigin(line: Pick<DocLine, "source" | "original" | "text" | "placeholder">) {
  if (line.placeholder) return { label: "Placeholder: write this yourself", tone: "warn" as const };
  if (!line.source) return { label: "Supplied by you", tone: "user" as const };
  const base = SOURCE_LABELS[line.source.kind] ?? "From your profile";
  if (line.original != null && line.original !== line.text)
    return { label: `${base}, edited by you`, tone: "edited" as const };
  return { label: base, tone: "profile" as const };
}

export const ANALYSIS_ORDER = [
  "supported",
  "not_shown",
  "partial",
  "not_found",
  "undetermined",
] as const;

/** The editable shape the API accepts (sources and originals stay on the server). */
export function toInput(content: DocContent) {
  return {
    header: {
      name: content.header.name ?? null,
      headline: content.header.headline ?? null,
      links: content.header.links ?? [],
    },
    sections: content.sections.map((s) => ({
      key: s.key,
      title: s.title,
      included: s.included ?? true,
      entries: (s.entries ?? []).map((e) => ({
        id: e.id,
        heading: e.heading ?? null,
        meta: e.meta ?? null,
        included: e.included ?? true,
        lines: (e.lines ?? []).map((l) => ({
          id: l.id,
          text: l.text,
          included: l.included ?? true,
        })),
      })),
    })),
  };
}

export function move<T>(items: T[], index: number, delta: number): T[] {
  const target = index + delta;
  if (target < 0 || target >= items.length) return items;
  const copy = items.slice();
  const [item] = copy.splice(index, 1);
  copy.splice(target, 0, item as T);
  return copy;
}

/** What stops a version being used as it is, or null: it is too long. */
export function tooLong(doc: { pages: number; max_pages: number }): string | null {
  if (doc.pages <= doc.max_pages) return null;
  return `This version is ${doc.pages} pages long. Keep it to ${doc.max_pages}: hide some lines, or let SCREED hide the least relevant ones.`;
}

export function downloadHref(documentId: string, versionId: string, format: "pdf" | "docx") {
  return `/api/proxy/me/documents/${documentId}/versions/${versionId}/export?format=${format}`;
}
