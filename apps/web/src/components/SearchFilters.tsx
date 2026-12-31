import Link from "next/link";
import type { ReactNode } from "react";

import {
  EMPLOYMENT_TYPES,
  JOB_FUNCTIONS,
  SENIORITIES,
  SORTS,
  SUPPORT,
  WORK_MODES,
  activeFilters,
  fitQuery,
  pageHref,
} from "@/lib/search";
import { MAX_TERMS } from "@/lib/search-terms";
import {
  EMPLOYMENT_TYPE_LABELS,
  JOB_FUNCTION_LABELS,
  SENIORITY_LABELS,
  SUPPORT_LABELS,
  WORK_MODE_LABELS,
  label,
} from "@/lib/format";

import { FilterFold } from "./FilterFold";
import { Pop } from "./Pop";
import { PostedWithin } from "./PostedWithin";
import { SearchForm } from "./SearchForm";

/** Every role, place and filter of the search, each removable with one tap. */
export function ActiveFilters({ query }: { query: URLSearchParams }) {
  const { query: used } = fitQuery(query);
  const filters = activeFilters(query).filter(({ key, value }) => used.has(key, value));
  if (!filters.length) return null;
  return (
    <div className="row">
      <ul className="chips" aria-label="Active filters">
        {filters.map((filter) => (
          <li key={`${filter.key}-${filter.value}`}>
            <Link href={filter.without}>
              <span className="visually-hidden">Remove filter: </span>
              {filter.text}
              <span aria-hidden="true"> ×</span>
            </Link>
          </li>
        ))}
      </ul>
      {filters.length > 1 ? (
        <Link className="small" href="/jobs">
          Clear all
        </Link>
      ) : null}
    </div>
  );
}

function Limit({ id, what }: { id: string; what: string }) {
  return (
    <p id={id} className="small error-text" role="alert">
      You can search for up to {MAX_TERMS} {what} at once. Remove one below first, and what you
      typed is added.
    </p>
  );
}

const TERMS: readonly string[] = ["q", "location", "place", "search_in"];

/**
 * The search, in one place: words, place, and filters that open when needed.
 * Each search adds what is in the two boxes to the roles and places that are there already
 * (listed by `ActiveFilters`), so those travel along as hidden fields.
 * A plain GET form, so it works without JavaScript and every result has its own URL.
 */
export function SearchFilters({ query: asked }: { query: URLSearchParams }) {
  const { query, extra } = fitQuery(asked);
  const all = (key: string) => query.getAll(key);
  const show = (
    <button className="button button--small search__apply" type="submit">
      Show results
    </button>
  );
  const pop = (label: string, active: number, children: ReactNode) => (
    <Pop label={active ? `${label} (${active})` : label} active={active > 0}>
      {children}
      {show}
    </Pop>
  );
  const group = (
    name: string,
    legend: string,
    options: readonly string[],
    labels: Record<string, string>,
    short = legend,
  ) =>
    pop(
      short,
      all(name).length,
      <fieldset>
        <legend>{legend}</legend>
        <div className="checks">
          {options.map((value) => (
            <label key={value}>
              <input
                type="checkbox"
                name={name}
                value={value}
                defaultChecked={all(name).includes(value)}
              />
              {label(labels, value)}
            </label>
          ))}
        </div>
      </fieldset>,
    );
  const more = ["country", "skill", "salary_min", "support"].filter((key) => query.has(key)).length;
  const narrowed =
    activeFilters(query).filter(({ key }) => !TERMS.includes(key)).length +
    (query.has("sort") ? 1 : 0);
  return (
    <SearchForm current={pageHref("/jobs", asked, null).split("?")[1] ?? ""}>
      {[...query]
        .filter(([key]) => TERMS.includes(key))
        .map(([key, value]) => (
          <input key={`${key}-${value}`} type="hidden" name={key} value={value} />
        ))}
      <div className="search__main">
        <div className="field">
          <label htmlFor="q" className="visually-hidden">
            Keywords
          </label>
          <input
            id="q"
            name="q"
            type="search"
            defaultValue={extra.q.join(", ")}
            maxLength={200}
            placeholder={query.has("q") ? "Add another role" : "Title, skill or company"}
            aria-describedby={extra.q.length ? "q-limit" : undefined}
            autoComplete="off"
            data-term
          />
        </div>
        <div className="field">
          <label htmlFor="location" className="visually-hidden">
            Location
          </label>
          <input
            id="location"
            name="place"
            type="text"
            defaultValue={extra.place.join("; ")}
            maxLength={100}
            placeholder={
              query.has("place") || query.has("location")
                ? "Add another location"
                : "City, country or region"
            }
            aria-describedby={extra.place.length ? "location-limit" : undefined}
            autoComplete="off"
            data-term
          />
        </div>
        <button className="button" type="submit">
          Search
        </button>
      </div>
      {extra.q.length ? <Limit id="q-limit" what="roles" /> : null}
      {extra.place.length ? <Limit id="location-limit" what="locations" /> : null}
      <FilterFold active={narrowed}>
        {group("work_mode", "Work arrangement", WORK_MODES, WORK_MODE_LABELS, "Arrangement")}
        {group("seniority", "Seniority", SENIORITIES, SENIORITY_LABELS)}
        {group(
          "employment_type",
          "Employment type",
          EMPLOYMENT_TYPES,
          EMPLOYMENT_TYPE_LABELS,
          "Employment",
        )}
        {group("job_function", "Job function", JOB_FUNCTIONS, JOB_FUNCTION_LABELS, "Function")}
        {pop(
          "More",
          more,
          <>
            <fieldset>
              <legend>The employer offers</legend>
              <div className="checks">
                {SUPPORT.map((value) => (
                  <label key={value}>
                    <input
                      type="checkbox"
                      name="support"
                      value={value}
                      defaultChecked={all("support").includes(value)}
                    />
                    {label(SUPPORT_LABELS, value)}
                  </label>
                ))}
              </div>
              <p className="hint">Only jobs whose advert says so. Many adverts do not say.</p>
            </fieldset>
            <div className="field">
              <label htmlFor="country">Country code</label>
              <input
                id="country"
                name="country"
                type="text"
                defaultValue={query.get("country") ?? ""}
                maxLength={2}
                pattern="[A-Za-z]{2}"
                aria-describedby="country-hint"
              />
              <span id="country-hint" className="hint">
                Two letters, e.g. NG. Includes remote jobs open to that country.
              </span>
            </div>
            <div className="field">
              <label htmlFor="skill">Skill</label>
              <input
                id="skill"
                name="skill"
                type="text"
                defaultValue={query.get("skill") ?? ""}
                maxLength={80}
              />
            </div>
            <fieldset>
              <legend>Minimum salary</legend>
              <div className="salary-row">
                <label className="visually-hidden" htmlFor="salary_min">
                  Amount
                </label>
                <input
                  id="salary_min"
                  name="salary_min"
                  type="number"
                  min={0}
                  step={1}
                  defaultValue={query.get("salary_min") ?? ""}
                />
                <label className="visually-hidden" htmlFor="currency">
                  Currency
                </label>
                <input
                  id="currency"
                  name="currency"
                  type="text"
                  maxLength={3}
                  placeholder="USD"
                  defaultValue={query.get("currency") ?? ""}
                />
              </div>
              <p className="hint">Salaries are compared in the same currency only.</p>
            </fieldset>
          </>,
        )}
        <PostedWithin className="search__sort" chosen={query.get("posted_within_days")} />
        <div className="search__sort">
          <label htmlFor="sort">Sort by</label>
          <select id="sort" name="sort" defaultValue={query.get("sort") ?? ""}>
            <option value="">
              {query.get("q") ? "Best keyword match" : "Date posted, newest first"}
            </option>
            {SORTS.filter(
              (sort) => query.has("q") || sort === "salary" || query.get("sort") === sort,
            ).map((sort) => (
              <option key={sort} value={sort}>
                {sort === "relevance"
                  ? "Relevance"
                  : sort === "recent"
                    ? "Date posted, newest first"
                    : query.has("currency")
                      ? "Highest salary"
                      : "Highest salary (needs a currency above)"}
              </option>
            ))}
          </select>
        </div>
        <button className="button search__apply-all" type="submit">
          Show results
        </button>
      </FilterFold>
    </SearchForm>
  );
}
