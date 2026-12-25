import type { SupportContactPublic } from "@/lib/api/types";

export type ContactKind = SupportContactPublic["kind"];

export const CONTACT_KINDS: Record<
  ContactKind,
  { name: string; field: string; example: string; type: "email" | "tel" | "text" | "url" }
> = {
  email: { name: "E-mail", field: "E-mail address", example: "help@example.com", type: "email" },
  whatsapp: {
    name: "WhatsApp",
    field: "Number with country code",
    example: "+234 801 234 5678",
    type: "tel",
  },
  phone: {
    name: "Phone",
    field: "Number with country code",
    example: "+234 801 234 5678",
    type: "tel",
  },
  telegram: { name: "Telegram", field: "Telegram name", example: "@screed_help", type: "text" },
  other: { name: "Other", field: "Web address", example: "https://example.com/help", type: "url" },
};

/** The list with one contact moved a place up (-1) or down (1). */
export function moved(ids: string[], id: string, by: -1 | 1): string[] {
  const from = ids.indexOf(id);
  const to = from + by;
  if (from < 0 || to < 0 || to >= ids.length) return ids;
  const next = [...ids];
  [next[from], next[to]] = [next[to]!, next[from]!];
  return next;
}
