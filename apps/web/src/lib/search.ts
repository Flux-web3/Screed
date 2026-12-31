/**
 * Job-search filters. The allowed values mirror the API contract and are
 * checked against openapi.json by a unit test, so they cannot drift.
 * The browser URL is the single source of truth (works without JavaScript).
 */
import {
  EMPLOYMENT_TYPE_LABELS,
  JOB_FUNCTION_LABELS,
  SENIORITY_LABELS,
  SUPPORT_LABELS,
  WORK_MODE_LABELS,
  label,
} from "./format";
import { MAX_TERMS, distinct, splitPlaces } from "./search-terms";

export const WORK_MODES = ["remote", "hybrid", "on_site"] as const;
export const SENIORITIES = [
  "intern",
  "junior",
  "mid",
  "senior",
  "lead",
  "principal",
  "executive",
] as const;
export const EMPLOYMENT_TYPES = [
  "full_time",
  "part_time",
  "contract",
  "temporary",
  "internship",
  "freelance",
] as const;
export const JOB_FUNCTIONS = [
  "engineering",
  "data",
  "design",
  "product",
  "marketing",
  "sales",
  "customer_success",
  "operations",
  "finance",
  "people",
  "legal",
  "writing",
  "healthcare",
  "education",
  "administration",
  "hospitality",
  "transport",
  "trades",
  "facilities",
] as const;
export const SUPPORT = ["visa_sponsorship", "relocation"] as const;
export const SORTS = ["relevance", "recent", "salary"] as const;
export const POSTED_WITHIN = [1, 3, 7, 14, 30] as const;

const MULTI = {
  work_mode: WORK_MODES as readonly string[],
  seniority: SENIORITIES as readonly string[],
  employment_type: EMPLOYMENT_TYPES as readonly string[],
  job_function: JOB_FUNCTIONS as readonly string[],
  support: SUPPORT as readonly string[],
};

export type RawParams = Record<string, string | string[] | undefined>;

function values(raw: RawParams, key: string): string[] {
  const value = raw[key];
  if (value === undefined) return [];
  return (Array.isArray(value) ? value : [value]).map((v) => v.trim()).filter(Boolean);
}

/** The words for a "Date posted" filter. Every list goes back 30 days at most. */
export const postedLabel = (days: number): string =>
  days === 1 ? "Last 24 hours" : `Last ${days} days`;

/** The value of a "Date posted" filter in a page address, if it is one of the choices. */
export function postedWithin(raw: RawParams): number | null {
  const days = Number(values(raw, "posted_within_days")[0]);
  return (POSTED_WITHIN as readonly number[]).includes(days) ? days : null;
}

/**
 * Turn page search params into the API query. Unknown keys and invalid values
 * are dropped (the API would reject them with 422).
 */
export function jobQuery(raw: RawParams, pageSize = 20): URLSearchParams {
  const query = new URLSearchParams();
  // Never cut to the allowed number: the page says when there are too many.
  for (const q of distinct(values(raw, "q"))) query.append("q", q.slice(0, 200));
  // Only with words to look for: a link that keeps it alone would mean nothing.
  if (query.has("q") && values(raw, "search_in")[0] === "advert") query.set("search_in", "advert");
  // `location` is looked for as written (older links and saved searches); `place` is what the
  // page sends, where a country or region also finds the remote jobs open there.
  for (const text of distinct(values(raw, "location")))
    query.append("location", text.slice(0, 100));
  for (const place of splitPlaces(values(raw, "place").join(";")))
    query.append("place", place.slice(0, 100));
  for (const country of values(raw, "country").slice(0, 10)) {
    if (/^[A-Za-z]{2}$/.test(country)) query.append("country", country.toUpperCase());
  }
  for (const [key, allowed] of Object.entries(MULTI)) {
    for (const value of values(raw, key)) if (allowed.includes(value)) query.append(key, value);
  }
  for (const skill of values(raw, "skill").slice(0, 10)) query.append("skill", skill.slice(0, 80));
  const salary = values(raw, "salary_min")[0];
  const currency = values(raw, "currency")[0];
  const sort = values(raw, "sort")[0];
  // Salaries are never converted, so an amount and "Highest salary" both need a currency.
  if (currency && /^[A-Za-z]{3}$/.test(currency)) {
    const amount = salary && /^\d{1,9}$/.test(salary);
    if (amount) query.set("salary_min", salary);
    if (amount || sort === "salary") query.set("currency", currency.toUpperCase());
  }
  const within = postedWithin(raw);
  if (within) query.set("posted_within_days", String(within));
  if (sort === "salary" ? query.has("currency") : (SORTS as readonly string[]).includes(sort ?? ""))
    query.set("sort", sort!);
  const cursor = values(raw, "cursor")[0];
  if (cursor && cursor.length <= 500) query.set("cursor", cursor);
  const companyId = values(raw, "company_id")[0];
  if (companyId && /^[0-9a-f-]{36}$/i.test(companyId)) query.set("company_id", companyId);
  query.set("limit", String(pageSize));
  return query;
}

/** The page URL for the next page: same filters, the API's opaque cursor. */
export function pageHref(basePath: string, query: URLSearchParams, cursor: string | null): string {
  const next = new URLSearchParams(query);
  next.delete("limit");
  if (cursor) next.set("cursor", cursor);
  else next.delete("cursor");
  const qs = next.toString();
  return qs ? `${basePath}?${qs}` : basePath;
}

export function hasFilters(query: URLSearchParams): boolean {
  return [...query.keys()].some(
    (k) => !["limit", "cursor", "sort", "currency", "search_in"].includes(k),
  );
}

export type Fitted = { query: URLSearchParams; extra: { q: string[]; place: string[] } };

/** The part of a query that one search can take, and the roles and places beyond it. */
export function fitQuery(query: URLSearchParams): Fitted {
  const fitted = new URLSearchParams();
  const extra: Fitted["extra"] = { q: [], place: [] };
  let roles = 0;
  let places = 0;
  for (const [key, value] of query) {
    if (key === "q" && ++roles > MAX_TERMS) extra.q.push(value);
    else if ((key === "place" || key === "location") && ++places > MAX_TERMS)
      extra.place.push(value);
    else fitted.append(key, value);
  }
  return { query: fitted, extra };
}

/** The URL filters of /jobs as a saved-search query (`POST /v1/me/saved-searches`). */
export function savedSearchQuery(query: URLSearchParams): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [param, field] of [
    ["q", "roles"],
    ["location", "locations"],
  ] as const) {
    const items = query.getAll(param);
    if (items.length === 1) out[param] = items[0];
    else if (items.length) out[field] = items;
  }
  if (query.get("search_in")) out.search_in = query.get("search_in");
  const lists: Record<string, string> = {
    place: "places",
    country: "countries",
    work_mode: "work_modes",
    seniority: "seniorities",
    employment_type: "employment_types",
    job_function: "job_functions",
    support: "support",
    skill: "skills",
  };
  for (const [param, field] of Object.entries(lists)) {
    const items = query.getAll(param);
    if (items.length) out[field] = items;
  }
  const salary = query.get("salary_min");
  const currency = query.get("currency");
  if (salary && currency) {
    out.salary_min = Number(salary);
    out.currency = currency;
  }
  return out;
}

/** A saved-search query back as /jobs URL parameters. */
export function searchHref(saved: Record<string, unknown>): string {
  const params = new URLSearchParams();
  const lists: Record<string, string> = {
    roles: "q",
    locations: "location",
    places: "place",
    countries: "country",
    work_modes: "work_mode",
    seniorities: "seniority",
    employment_types: "employment_type",
    job_functions: "job_function",
    skills: "skill",
  };
  for (const [key, value] of Object.entries(saved)) {
    if (Array.isArray(value))
      for (const item of value) params.append(lists[key] ?? key, String(item));
    else if (value !== null && value !== undefined && key !== "skills_match")
      params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `/jobs?${text}` : "/jobs";
}

/** A saved search in words, for people scanning a list of them. */
export function describeSearch(saved: Record<string, unknown>): string {
  const words = Object.entries(saved).flatMap(([key, value]) => {
    if (value === null || value === undefined || key === "skills_match" || key === "currency")
      return [];
    if (key === "salary_min")
      return [`from ${String(saved.currency ?? "")} ${String(value)}`.trim()];
    if (key === "search_in") return ["anywhere in the advert"];
    if (key === "q") return [`“${String(value)}”`];
    if (key === "roles" && Array.isArray(value)) return value.map((role) => `“${String(role)}”`);
    return (Array.isArray(value) ? value : [value]).map((v) => String(v).replace(/_/g, " "));
  });
  return words.join(", ") || "All open jobs";
}

const FILTER_LABELS: Record<string, Record<string, string>> = {
  work_mode: WORK_MODE_LABELS,
  employment_type: EMPLOYMENT_TYPE_LABELS,
  seniority: SENIORITY_LABELS,
  job_function: JOB_FUNCTION_LABELS,
  support: SUPPORT_LABELS,
};

export type ActiveFilter = { key: string; value: string; text: string; without: string };

/** Every filter in a query, in words, with the URL that removes just that one. */
export function activeFilters(query: URLSearchParams): ActiveFilter[] {
  const out: ActiveFilter[] = [];
  for (const [key, value] of query) {
    if (["limit", "cursor", "sort", "currency", "company_id"].includes(key)) continue;
    const rest = new URLSearchParams();
    for (const [k, v] of query) {
      if (k === key && v === value) continue;
      if (key === "salary_min" && k === "currency") continue;
      rest.append(k, v);
    }
    const labels = FILTER_LABELS[key];
    const text = labels
      ? (label(labels, value) ?? value)
      : key === "q"
        ? `“${value}”`
        : key === "salary_min"
          ? `From ${query.get("currency") ?? ""} ${value}`
          : key === "posted_within_days"
            ? postedLabel(Number(value))
            : key === "search_in"
              ? "Anywhere in the advert"
              : value;
    out.push({ key, value, text, without: pageHref("/jobs", rest, null) });
  }
  return out;
}
