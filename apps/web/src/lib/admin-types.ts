/**
 * Shapes of the read-only admin diagnostics the operator console renders
 * (GET /v1/admin/sources/readiness, /v1/admin/coverage, /v1/admin/coverage/quality,
 * /v1/admin/runs). The API returns them as untyped JSON objects, so they are
 * described here rather than generated from openapi.json.
 */

export type Known = "yes" | "no" | "unknown" | "not_applicable";
export type Requirement = { required: Known; detail: string };

export type ReadinessRow = {
  source_key: string;
  display_name: string;
  provider_family: string;
  source_kind: "fixture" | "live";
  classification: string;
  review_reference: string;
  authorization_status: string;
  is_enabled: boolean;
  disabled_reason: string | null;
  registered: boolean;
  synced: boolean;
  runnable: boolean;
  readiness_state: string;
  blockers: { code: string; detail: string }[];
  credentials: { required: string[]; configured: boolean | null };
  requirements: Record<
    "commercial_use" | "employer_permission" | "attribution" | "application_link",
    Requirement
  >;
  structured_data_allowed: Known;
  geography: string | null;
  country_basis: string;
  rate_limits: string | null;
  min_run_interval_seconds: number | null;
  evidence_required: string[];
  last_success_at: string | null;
  last_failure_at: string | null;
  latest_failure: string | null;
  health_status: string | null;
};

export type ReadinessPage = {
  total: number;
  limit: number;
  offset: number;
  by_state: Record<string, number>;
  items: ReadinessRow[];
};

export type CatalogueRow = {
  key: string;
  name: string;
  url: string;
  category: string;
  coverage: string;
  access: string;
  cost: string;
  authentication: string;
  attribution: string;
  apply_link: string;
  retention: string;
  finding: string;
  alternative: string;
  evidence: string | null;
  reviewed_on: string;
  permission: string;
  stage: number;
  stage_label: string;
  approved: boolean;
  sources: {
    source_key: string;
    is_enabled: boolean;
    disabled_reason: string | null;
    last_success_at: string | null;
    last_failure_at: string | null;
    last_error_summary: string | null;
    runs: number;
    fetched: number;
    inserted: number;
    updated: number;
    rejected: number;
    expired: number;
  }[];
};

export type CataloguePage = {
  total: number;
  by_stage: Record<string, number>;
  items: CatalogueRow[];
};

type CountShare = { count: number; share: number | null };

export type Distribution = {
  values: {
    value: string;
    jobs: number;
    source_declared: number;
    rule_derived: number;
    no_provenance: number;
  }[];
  unknown_jobs: number;
};

export type CoverageReport = {
  generated_at: string;
  scope: {
    source_key: string | null;
    include_closed: boolean;
    excluded_listings: { fixture_source_listings: number; synthetic_job_listings: number };
  };
  measurable: boolean;
  reason: string | null;
  warnings?: string[];
  totals: {
    listings: number;
    jobs: number;
    sources: number;
    jobs_with_multiple_listings: number;
  } | null;
  by_source:
    | {
        source_key: string;
        listings: number;
        jobs: number;
        last_success_at: string | null;
        has_successful_run: boolean;
      }[]
    | null;
  countries: {
    known: { country: string; jobs: number; listings: number }[];
    unknown: { jobs: number; listings: number };
    known_country_jobs_share: number | null;
  } | null;
  country_by_source: { source_key: string; country: string | null; listings: number }[] | null;
  distributions: Record<"work_mode" | "job_function" | "employment_type", Distribution> | null;
  freshness: {
    published_at_jobs: Record<string, number>;
    last_seen_listings: Record<string, number>;
  } | null;
  completeness:
    | ({ source_key: string; listings: number } & Record<string, CountShare | number | string>)[]
    | null;
  markets?: Markets | null;
};

export const MARKET_SEGMENTS = [
  "nigeria",
  "africa",
  "africa_remote",
  "global_remote",
  "remote_any",
  "salary_disclosed",
  "possibly_stale",
] as const;

export type Markets = { jobs: number; gaps: string[] } & Record<
  (typeof MARKET_SEGMENTS)[number],
  { count: number; share: number | null }
>;

export type DuplicateJob = {
  id: string;
  title: string;
  company_name: string | null;
  country_code: string | null;
  city: string | null;
  work_mode: string | null;
  employment_type: string | null;
  seniority: string | null;
  status: string;
  quality_score: number | null;
  published_at: string | null;
  first_seen_at: string;
  is_synthetic: boolean;
  sources: string[];
};

export type DuplicateCandidate = {
  id: string;
  confidence: number;
  evidence: {
    title_key: string;
    signals: string[];
    description_similarity?: number;
    published_gap_days?: number;
    suggested_canonical_job_id?: string;
  };
  status: "pending" | "merged" | "distinct" | "superseded";
  detected_at: string;
  canonical_job_id: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  job_a: DuplicateJob | null;
  job_b: DuplicateJob | null;
};

export type DuplicatePage = {
  status: DuplicateCandidate["status"];
  pending_total: number;
  items: DuplicateCandidate[];
};

export type QualityRow = {
  source_key: string;
  source_kind: string;
  synthetic: boolean;
  last_success_at: string | null;
  last_failure_at: string | null;
  last_problem_at: string | null;
  runs: number;
  succeeded: number;
  partial: number;
  failed: number;
  running: number;
  fetched: number;
  accepted: number;
  rejected: number;
  duplicates_in_run: number;
  merged_across_sources: number;
  rejections_by_reason: Record<string, number>;
  rejections_recorded: number;
  rejection_reasons_complete: boolean;
};

export type QualityReport = {
  generated_at: string;
  window_days: number;
  since: string;
  include_synthetic: boolean;
  sources: QualityRow[];
};

export type JobReportRow = {
  job_id: string;
  title: string;
  job_status: string;
  reports: number;
  reasons: string[];
  last_reported_at: string;
};

type Counts = { last_hour: number; last_24h: number; last_7d: number };
export type AbuseSignals = {
  registrations: Counts;
  failed_sign_ins: Counts;
  registration_limit_per_hour: number;
  rate_limit_scopes: { scope: string; active_clients: number; max_count: number }[];
};

export type RunRow = {
  id: string;
  source_key: string;
  status: string;
  trigger: string;
  started_at: string;
  finished_at: string | null;
  fetched_count: number;
  accepted_count: number;
  rejected_count: number;
  inserted_count: number;
  duplicate_count: number;
  error_code: string | null;
  error_summary: string | null;
};
