import Link from "next/link";

import {
  EMPLOYMENT_TYPES,
  JOB_FUNCTIONS,
  POSTED_WITHIN,
  SENIORITIES,
  SORTS,
  WORK_MODES,
} from "@/lib/search";
import {
  EMPLOYMENT_TYPE_LABELS,
  JOB_FUNCTION_LABELS,
  SENIORITY_LABELS,
  WORK_MODE_LABELS,
  label,
} from "@/lib/format";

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
  // Keywords first; the other filters fold away on phones and the Mini App so
  // results are on the first screen. Open whenever a filter is in use.
  const active = [...new Set(query.keys())].filter(
    (k) => !["q", "cursor", "limit", "sort"].includes(k),
  ).length;
  return (
    <form method="get" action="/jobs" role="search" aria-label="Job search filters">
      <div className="field">
        <label htmlFor="q">Keywords</label>
        <input
          id="q"
          name="q"
          type="search"
          defaultValue={query.get("q") ?? ""}
          maxLength={200}
          placeholder="Title, skill or company"
        />
      </div>
      <button className="button button--block filters__quick" type="submit">
        Search
      </button>
      <details className="filters-more" open={active > 0}>
        <summary>Filters{active ? ` (${active})` : ""}</summary>
        <div className="field">
          <label htmlFor="location">Location</label>
          <input
            id="location"
            name="location"
            type="text"
            defaultValue={query.get("location") ?? ""}
            maxLength={100}
            placeholder="City or region"
          />
        </div>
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
          <div className="row">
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
              style={{ flex: 2 }}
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
              style={{ flex: 1 }}
            />
          </div>
          <p className="hint small">Salaries are compared in the same currency only.</p>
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
        <div className="field">
          <label htmlFor="sort">Sort by</label>
          <select id="sort" name="sort" defaultValue={query.get("sort") ?? ""}>
            <option value="">Best match for keywords, else newest</option>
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
        <div className="row">
          <button className="button" type="submit">
            Apply filters
          </button>
          <Link href="/jobs">Clear all</Link>
        </div>
      </details>
    </form>
  );
}
