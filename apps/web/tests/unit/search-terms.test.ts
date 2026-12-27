import { describe, expect, it } from "vitest";

import {
  activeFilters,
  describeSearch,
  fitQuery,
  jobQuery,
  savedSearchQuery,
  searchHref,
} from "@/lib/search";
import { distinct, splitPlaces, splitRoles } from "@/lib/search-terms";

import cases from "./place-cases.json";

describe("reading a typed list", () => {
  it.each(cases as [string, string[]][])("splits places like the API: %s", (text, expected) => {
    expect(splitPlaces(text)).toEqual(expected);
  });

  it("splits roles at commas, but not inside quotes", () => {
    expect(splitRoles("engineer -frontend, Nurse, nurse ,,")).toEqual([
      "engineer -frontend",
      "Nurse",
    ]);
    expect(splitRoles('"sales, marketing" lead, driver')).toEqual([
      '"sales, marketing" lead',
      "driver",
    ]);
    expect(splitRoles('12" pipes, plumber')).toEqual(['12" pipes', "plumber"]);
  });

  it("ignores blanks and repetitions", () => {
    expect(distinct([" Nurse", "nurse", "", "UX  Designer", "ux designer"])).toEqual([
      "Nurse",
      "UX  Designer",
    ]);
  });
});

describe("several roles and places in the address", () => {
  const url = "q=nurse&q=driver&location=Berlin&place=Nigeria&place=EMEA&work_mode=remote";
  const raw = {
    q: ["nurse", "driver", "Nurse"],
    location: "Berlin",
    place: ["Nigeria, EMEA"],
    work_mode: "remote",
  };

  it("keeps every value, also when there are too many", () => {
    const query = jobQuery(raw);
    query.delete("limit");
    expect(query.toString()).toBe(url);
    expect(fitQuery(query)).toEqual({ query, extra: { q: [], place: [] } });
    const six = fitQuery(jobQuery({ q: [..."abcdef"], location: "x", place: [..."abcdg"] }));
    expect(six.query.getAll("q")).toEqual([..."abcde"]);
    expect(six.query.getAll("place")).toEqual([..."abcd"]);
    expect(six.extra).toEqual({ q: ["f"], place: ["g"] });
    // An address from before means what it meant: one role, commas and all.
    expect(jobQuery({ q: "nurse, driver" }).getAll("q")).toEqual(["nurse, driver"]);
    expect(jobQuery({ location: "Nigeria, Ghana" }).getAll("location")).toEqual(["Nigeria, Ghana"]);
  });

  it("removes one value at a time", () => {
    const [nurse] = activeFilters(jobQuery(raw));
    expect(nurse?.without).toBe(`/jobs?${url.replace("q=nurse&", "")}`);
  });

  it("saves every value and opens the same search again", () => {
    const saved = savedSearchQuery(new URLSearchParams(url));
    expect(saved).toEqual({
      roles: ["nurse", "driver"],
      location: "Berlin",
      places: ["Nigeria", "EMEA"],
      work_modes: ["remote"],
    });
    expect(searchHref(saved)).toBe(`/jobs?${url}`);
    expect(describeSearch(saved)).toBe("“nurse”, “driver”, Berlin, Nigeria, EMEA, remote");
    // One value is stored as it always was.
    expect(savedSearchQuery(new URLSearchParams("q=nurse&location=Lagos"))).toEqual({
      q: "nurse",
      location: "Lagos",
    });
  });
});
