import { describe, expect, it } from "vitest";

import { countryCode, countryName, findPlaces } from "@/lib/places";

const place = (value: string, label: string, name = label, count = 0, in_profile = false) => ({
  value,
  label,
  name,
  kind: value.length === 2 ? ("country" as const) : ("area" as const),
  count,
  in_profile,
});
const PLACES = [
  place("worldwide", "Worldwide"),
  place("NG", "Nigeria", "Nigeria", 3),
  place("GH", "Ghana", "Ghana", 0, true),
  place("NE", "Niger"),
  place("CI", "Côte d'Ivoire"),
  place("US", "USA", "United States"),
];
const found = (search: string) => findPlaces(PLACES, search).map((p) => p.value);

describe("finding a place", () => {
  it("offers what has matches or is in the profile before a search", () => {
    expect(found("")).toEqual(["worldwide", "NG", "GH"]);
  });
  it("finds by the start of a word, without accents, by short name and by code", () => {
    expect(found("nig")).toEqual(["NG", "NE"]);
    expect(found(" cote ")).toEqual(["CI"]);
    expect(found("states")).toEqual(["US"]);
    expect(found("usa")).toEqual(["US"]);
    expect(found("ng")).toEqual(["NG"]);
    expect(found("ana")).toEqual([]);
  });
});

describe("countries in the profile form", () => {
  it("reads names, short names and codes, and leaves the rest to the API", () => {
    expect(["Nigeria", "gh", "UK", "united kingdom", "usa", "Atlantis"].map(countryCode)).toEqual([
      "NG",
      "GH",
      "GB",
      "GB",
      "US",
      "ATLANTIS",
    ]);
  });
  it("names every code so that it is read back as the same code", () => {
    for (const code of ["NG", "GB", "US", "AE", "CI", "CD", "HK", "TR", "BA"])
      expect(countryCode(countryName(code))).toBe(code);
    expect(countryName("not a code")).toBe("not a code");
  });
});
