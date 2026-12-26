/** Preference form <-> API Criteria conversion (pure; unit-tested). Validation
 *  rules stay in the API; this only shapes input. */
import type { Criteria, PreferenceOut } from "./api/types";
import { countryCode, countryName } from "./places";

export const MAX_PROFILES = 5;

export type PreferenceForm = {
  name: string;
  titles: string;
  job_functions: string[];
  seniorities: string[];
  employment_types: string[];
  work_modes: string[];
  countries: string;
  remote_areas: string[];
  locations: string;
  required_skills: string;
  preferred_skills: string;
  excluded_skills: string;
  excluded_keywords: string;
  willing_to_relocate: boolean;
  salary_minimum: string;
  salary_currency: string;
  salary_period: string;
  salary_strict: boolean;
  include_in_alerts: boolean;
  alert_min_score: string;
};

export function splitList(value: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of value.split(/[,\n]/)) {
    const item = part.trim().replace(/\s+/g, " ");
    if (item && !seen.has(item.toLowerCase())) {
      seen.add(item.toLowerCase());
      out.push(item);
    }
  }
  return out;
}

export function emptyForm(): PreferenceForm {
  return {
    name: "",
    titles: "",
    job_functions: [],
    seniorities: [],
    employment_types: [],
    work_modes: [],
    countries: "",
    remote_areas: [],
    locations: "",
    required_skills: "",
    preferred_skills: "",
    excluded_skills: "",
    excluded_keywords: "",
    willing_to_relocate: false,
    salary_minimum: "",
    salary_currency: "",
    salary_period: "year",
    salary_strict: false,
    include_in_alerts: true,
    alert_min_score: "",
  };
}

type Stored = Partial<Criteria> & {
  salary?: {
    minimum?: number | string | null;
    currency?: string;
    period?: string;
    strict?: boolean;
  } | null;
};

export function formFromProfile(profile: PreferenceOut): PreferenceForm {
  const c = profile.criteria as Stored;
  const n = profile.notifications as { include_in_alerts?: boolean; min_score?: number | null };
  const join = (v?: string[]) => (v ?? []).join(", ");
  return {
    name: profile.name,
    titles: join(c.titles),
    job_functions: [...(c.job_functions ?? [])],
    seniorities: [...(c.seniorities ?? [])],
    employment_types: [...(c.employment_types ?? [])],
    work_modes: [...(c.work_modes ?? [])],
    countries: join(c.countries?.map(countryName)),
    remote_areas: [...(c.remote_areas ?? [])],
    locations: join(c.locations),
    required_skills: join(c.required_skills),
    preferred_skills: join(c.preferred_skills),
    excluded_skills: join(c.excluded_skills),
    excluded_keywords: join(c.excluded_keywords),
    willing_to_relocate: Boolean(c.willing_to_relocate),
    salary_minimum: c.salary?.minimum != null ? String(c.salary.minimum) : "",
    salary_currency: c.salary?.currency ?? "",
    salary_period: c.salary?.period ?? "year",
    salary_strict: Boolean(c.salary?.strict),
    include_in_alerts: n.include_in_alerts ?? true,
    alert_min_score: n.min_score != null ? String(n.min_score) : "",
  };
}

export function payloadFromForm(form: PreferenceForm) {
  const criteria: Record<string, unknown> = {
    schema_version: 1,
    titles: splitList(form.titles),
    job_functions: form.job_functions,
    seniorities: form.seniorities,
    employment_types: form.employment_types,
    work_modes: form.work_modes,
    countries: splitList(form.countries).map(countryCode),
    remote_areas: form.remote_areas,
    locations: splitList(form.locations),
    required_skills: splitList(form.required_skills),
    preferred_skills: splitList(form.preferred_skills),
    excluded_skills: splitList(form.excluded_skills),
    excluded_keywords: splitList(form.excluded_keywords),
    willing_to_relocate: form.willing_to_relocate,
  };
  if (form.salary_minimum.trim() && form.salary_currency.trim()) {
    criteria.salary = {
      minimum: form.salary_minimum.trim(),
      currency: form.salary_currency.trim().toUpperCase(),
      period: form.salary_period,
      strict: form.salary_strict,
    };
  }
  const score = form.alert_min_score.trim();
  return {
    name: form.name.trim() || "My preferences",
    criteria,
    notifications: {
      include_in_alerts: form.include_in_alerts,
      min_score: score === "" ? null : Number(score),
    },
  };
}
