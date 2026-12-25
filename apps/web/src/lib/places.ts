/** Locations: finding them by name, and naming the ones a profile stores as codes. */
import type { MatchPlace } from "./api/types";

/** In the order they are offered. The API decides what each one covers. */
export const REMOTE_AREA_LABELS: Record<string, string> = {
  worldwide: "Worldwide",
  emea: "EMEA",
  africa: "Africa",
  europe: "Europe",
  middle_east: "Middle East",
  apac: "APAC",
  asia: "Asia",
  oceania: "Oceania",
  north_america: "North America",
  latam: "LATAM",
};
export const REMOTE_AREAS = Object.keys(REMOTE_AREA_LABELS);

const plain = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();

/**
 * Without a search: the areas, and the countries that have matches or are in the profile.
 * With one: everything whose name has a word that starts with it, or whose code it is.
 */
export function findPlaces(places: MatchPlace[], search: string): MatchPlace[] {
  const wanted = plain(search);
  if (!wanted) return places.filter((p) => p.kind === "area" || p.count > 0 || p.in_profile);
  return places.filter(
    (p) =>
      plain(p.value) === wanted ||
      [p.label, p.name].some((name) => ` ${plain(name)}`.includes(` ${wanted}`)),
  );
}

const names = new Intl.DisplayNames("en", { type: "region", fallback: "none" });

export function countryName(code: string): string {
  try {
    return names.of(code) ?? code;
  } catch {
    return code;
  }
}

let codes: Map<string, string> | null = null;

/** The code for a country typed as a name or as a code. Anything else is left as it is,
 *  for the API to refuse. */
export function countryCode(text: string): string {
  if (!codes) {
    codes = new Map([
      ["uk", "GB"],
      ["usa", "US"],
      ["uae", "AE"],
    ]);
    const letters = [..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"];
    for (const a of letters)
      for (const b of letters) {
        const name = names.of(a + b);
        if (name && !codes.has(plain(name))) codes.set(plain(name), a + b);
      }
  }
  return codes.get(plain(text)) ?? text.trim().toUpperCase();
}
