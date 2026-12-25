import Link from "next/link";
import type { ReactNode } from "react";

import {
  EMPLOYMENT_TYPES,
  JOB_FUNCTIONS,
  POSTED_WITHIN,
  SENIORITIES,
  SORTS,
  WORK_MODES,
  activeFilters,
} from "@/lib/search";
import {
  EMPLOYMENT_TYPE_LABELS,
  JOB_FUNCTION_LABELS,
  SENIORITY_LABELS,
  WORK_MODE_LABELS,
  label,
} from "@/lib/format";

import { FilterFold } from "./FilterFold";
import { Pop } from "./Pop";

/** What is narrowing the results, each removable with one tap. */
export function ActiveFilters({ query }: { query: URLSearchParams }) {
  const filters = activeFilters(query);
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

/**
 * The search, in one place: words, place, and filters that open when needed.
 * A plain GET form, so it works without JavaScript and every result has its own URL.
 */
export function SearchFilters({ query }: { query: URLSearchParams }) {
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
  const more = ["country", "skill", "salary_min", "posted_within_days"].filter((key) =>
    query.has(key),
  ).length;
  const narrowed =
    activeFilters(query).filter(({ key }) => key !== "q" && key !== "location").length +
    (query.has("sort") ? 1 : 0);
  return (
    <form method="get" action="/jobs" role="search" aria-label="Job search" className="search">
      <div className="search__main">
        <div className="field">
          <label htmlFor="q" className="visually-hidden">
            Keywords
          </label>
          <input
            id="q"
            name="q"
            type="search"
            defaultValue={query.get("q") ?? ""}
            maxLength={200}
            placeholder="Title, skill or company"
          />
        </div>
        <div className="field">
          <label htmlFor="location" className="visually-hidden">
            Location
          </label>
          <input
            id="location"
            name="location"
            type="text"
            defaultValue={query.get("location") ?? ""}
            maxLength={100}
            placeholder="City or region"
          />
        </div>
        <button className="button" type="submit">
          Search
        </button>
      </div>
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
            <div className="field">
              <label htmlFor="posted_within_days">Posted within</label>
              <select
                id="posted_within_days"
                name="posted_within_days"
                defaultValue={query.get("posted_within_days") ?? ""}
              >
                <option value="">Any time</option>
                {POSTED_WITHIN.map((days) => (
                  <option key={days} value={days}>
                    {days === 1 ? "24 hours" : `${days} days`}
                  </option>
                ))}
              </select>
            </div>
          </>,
        )}
        <div className="search__sort">
          <label htmlFor="sort">Sort by</label>
          <select id="sort" name="sort" defaultValue={query.get("sort") ?? ""}>
            <option value="">{query.get("q") ? "Best keyword match" : "Newest"}</option>
            {SORTS.map((sort) => (
              <option key={sort} value={sort}>
                {sort === "relevance"
                  ? "Relevance"
                  : sort === "recent"
                    ? "Most recent"
                    : "Highest salary"}
              </option>
            ))}
          </select>
        </div>
        <button className="button search__apply-all" type="submit">
          Show results
        </button>
      </FilterFold>
    </form>
  );
}
