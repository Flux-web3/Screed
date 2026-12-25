/**
 * Reading a typed list of roles or places. The API splits places by the same rules
 * (`geo.split_places`); both are tested on `tests/unit/place-cases.json`.
 */
import names from "./place-names.json";

/** Roles, and places, in one search. The API refuses more. */
export const MAX_TERMS = 5;

const KNOWN: ReadonlySet<string> = new Set(names);

const clean = (text: string) => text.trim().split(/\s+/).join(" ");

/** Without blanks and repetitions, in the order given. */
export function distinct(values: string[]): string[] {
  const seen = new Set<string>();
  return values
    .map((value) => value.trim())
    .filter((value) => {
      const key = clean(value).toLowerCase();
      if (!value || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
}

/**
 * "Nigeria, Ghana" is two places; "Lagos, Nigeria" and "Austin, TX" are one, a town in its
 * country or state.
 */
export function splitPlaces(text: string): string[] {
  const found: string[] = [];
  for (const chunk of text.split(/[;\n]/)) {
    let waiting: string[] = [];
    for (const part of chunk.split(",").map(clean).filter(Boolean)) {
      const closes =
        KNOWN.has(part.toLowerCase().replace(/\s*\([^)]*\)/g, "")) || /^[A-Z]{2}$/.test(part);
      if (closes) {
        const town = waiting.pop();
        found.push(...waiting, town ? `${town}, ${part}` : part);
        waiting = [];
      } else waiting.push(part);
    }
    found.push(...waiting);
  }
  return distinct(found);
}

/** "nurse, driver" is two roles. A comma inside "quotes" belongs to the phrase. */
export const splitRoles = (text: string): string[] =>
  distinct(text.match(/(?:"[^"]*"|[^,;\n])+/g) ?? []);
