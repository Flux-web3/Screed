import Link from "next/link";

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

const SEARCH_FORM = "job-search";

/**
 * Keywords, place and order: always on screen, above the results. The controls
 * belong to the filter form below (`form=`), so there is one search, not two.
 */
export function SearchHead({ query }: { query: URLSearchParams }) {
  return (
    <div className="search-head">
      <div className="field">
        <label htmlFor="q">Keywords</label>
        <input
          id="q"
          name="q"
          form={SEARCH_FORM}
          type="search"
          defaultValue={query.get("q") ?? ""}
          maxLength={200}
          placeholder="Title, skill or company"
        />
      </div>
      <div className="field">
        <label htmlFor="location">Location</label>
        <input
          id="location"
          name="location"
          form={SEARCH_FORM}
          type="text"
          defaultValue={query.get("location") ?? ""}
          maxLength={100}
          placeholder="City or region"
        />
      </div>
      <div className="field">
        <label htmlFor="sort">Sort by</label>
        <select id="sort" name="sort" form={SEARCH_FORM} defaultValue={query.get("sort") ?? ""}>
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
      <button className="button" type="submit" form={SEARCH_FORM}>
        Search
      </button>
    </div>
  );
}

/** What is narrowing the results, each removable with one tap. */
export function ActiveFilters({ query }: { query: URLSearchParams }) {
  const filters = activeFilters(query);
  if (!filters.length) return null;
  return (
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
  );
}

/** A plain GET form: filtering works without JavaScript and every result URL is shareable. */
export function SearchFilters({ query }: { query: URLSearchParams }) {
  const all = (key: string) => query.getAll(key);
  const group = (
    name: string,
    legend: string,
    options: readonly string[],
    labels: Record<string, string>,
  ) => (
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
    </fieldset>
  );
  // The other filters fold away on phones and in the Mini App so results are on
  // the first screen; on wide screens the stylesheet keeps them open.
  const active = activeFilters(query).filter((f) => f.key !== "q" && f.key !== "location").length;
  return (
    <form
      id={SEARCH_FORM}
      method="get"
      action="/jobs"
      role="search"
      aria-label="Job search filters"
      className="panel"
    >
      <details className="filters-more" open={active > 0}>
        <summary>Filters{active ? ` (${active})` : ""}</summary>
        <div className="filters">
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
          {group("work_mode", "Work arrangement", WORK_MODES, WORK_MODE_LABELS)}
          {group("employment_type", "Employment type", EMPLOYMENT_TYPES, EMPLOYMENT_TYPE_LABELS)}
          {group("seniority", "Seniority", SENIORITIES, SENIORITY_LABELS)}
          {group("job_function", "Job function", JOB_FUNCTIONS, JOB_FUNCTION_LABELS)}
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
          <div className="row">
            <button className="button" type="submit">
              Apply filters
            </button>
            <Link href="/jobs">Clear all</Link>
          </div>
        </div>
      </details>
    </form>
  );
}
