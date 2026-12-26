"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { MatchPlace } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { findPlaces } from "@/lib/places";

import { Pop } from "./Pop";

/** Jobs without a stated place can be looked at, but are nothing a profile can ask for. */
const UNSTATED = "unstated";

/**
 * Locations to narrow the matches by. The boxes are fields of the form around them, so
 * the filter is part of the address; "Add to my profile" makes it part of the matching.
 */
export function PlaceFilter({
  places,
  chosen,
  preferenceId,
}: {
  places: MatchPlace[];
  chosen: string[];
  preferenceId: string;
}) {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set(chosen));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; failed?: boolean } | null>(null);

  const found = new Set(findPlaces(places, search).map((place) => place.value));
  const toAdd = places.filter(
    (place) => ticked.has(place.value) && !place.in_profile && place.value !== UNSTATED,
  );

  const toggle = (value: string) =>
    setTicked((before) => {
      const after = new Set(before);
      if (!after.delete(value)) after.add(value);
      return after;
    });

  const add = async () => {
    setBusy(true);
    setMessage(null);
    let saved = false;
    try {
      await api(`me/preferences/${preferenceId}/places`, {
        method: "POST",
        body: { places: toAdd.map((place) => place.value) },
      });
      saved = true;
      await api(`me/preferences/${preferenceId}/recalculate`, { method: "POST" });
      setMessage({ text: "Added to your profile. Your matches are up to date." });
    } catch (caught) {
      setMessage(
        saved
          ? {
              text: `Added to your profile, but your matches are not updated yet. ${errorMessage(caught)}`,
              failed: true,
            }
          : { text: errorMessage(caught), failed: true },
      );
    } finally {
      setBusy(false);
      if (saved) router.refresh();
    }
  };

  const group = (kind: MatchPlace["kind"], legend: string) => {
    const all = places.filter((place) => place.kind === kind);
    const shown = all.filter((place) => found.has(place.value));
    return (
      <fieldset hidden={!shown.length}>
        <legend>{legend}</legend>
        <div className="checks">
          {all.map((place) =>
            // A ticked box that the search does not find still counts, so it stays in the form.
            found.has(place.value) || ticked.has(place.value) ? (
              <label key={place.value} hidden={!found.has(place.value)}>
                <input
                  type="checkbox"
                  name="place"
                  value={place.value}
                  checked={ticked.has(place.value)}
                  onChange={() => toggle(place.value)}
                />
                <span>
                  {place.label} <span className="muted">{place.count}</span>
                  <span className="visually-hidden">
                    {place.count === 1 ? " match" : " matches"}
                  </span>
                </span>
              </label>
            ) : null,
          )}
        </div>
      </fieldset>
    );
  };

  return (
    <Pop
      label={chosen.length ? `Locations (${chosen.length})` : "Locations"}
      active={chosen.length > 0}
      panelClassName="places"
    >
      <div className="field">
        <label htmlFor="place-search">Find a country or region</label>
        <input
          id="place-search"
          type="search"
          autoComplete="off"
          placeholder="Nigeria, EMEA, worldwide"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
      <div className="places__list">
        {group("area", "Remote, open to")}
        {group("country", "Country")}
        {found.size === 0 ? (
          <p className="small muted">No country or region by that name.</p>
        ) : null}
      </div>
      <div className="row">
        <button className="button button--small" type="submit">
          Show jobs
        </button>
        {toAdd.length ? (
          <button
            className="button button--secondary button--small"
            type="button"
            disabled={busy}
            onClick={add}
          >
            {busy ? "Adding…" : "Add to my profile"}
          </button>
        ) : null}
      </div>
      <p role="status" className={message?.failed ? "small error-text" : "small muted"}>
        {message?.text ??
          (toAdd.length
            ? "With these in your profile, remote jobs limited to other places are no longer matched."
            : "")}
      </p>
    </Pop>
  );
}
