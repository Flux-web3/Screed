// Deterministic TEST DOUBLES for the SCREED API (e2e and contract tests only).
// Every company is a fictional "Example …" organisation on example.com and
// nothing here is ever served by the real application. One job is marked
// is_synthetic=false only so the tests can check JSON-LD output for
// genuine-listing data; the rest are marked synthetic.

export const NOW = "2026-12-19T09:00:00Z";
export const PASSWORD = "correct horse battery staple";

const pad = (n) => String(n).padStart(12, "0");
export const jobId = (n) => `00000000-0000-4000-8000-${pad(n)}`;
export const companyId = (n) => `00000000-0000-4000-9000-${pad(n)}`;

export const COMPANIES = [
  {
    id: companyId(1),
    name: "Example Payments Ltd",
    open_jobs: 2,
    website_url: "https://payments.example.com",
  },
  { id: companyId(2), name: "Example Health Co", open_jobs: 23, website_url: null },
];

const company = (n) => ({ id: COMPANIES[n - 1].id, name: COMPANIES[n - 1].name });

function job(n, overrides = {}) {
  return {
    id: jobId(n),
    title: `Software Engineer ${n}`,
    company: company(2),
    location_text: null,
    city: null,
    country_code: "NG",
    work_mode: "on_site",
    employment_type: "full_time",
    seniority: "mid",
    job_function: "engineering",
    salary: null,
    skills: ["TypeScript"],
    status: "open",
    is_synthetic: true,
    published_at: "2026-12-10T08:00:00Z",
    listed_at: "2026-12-10T08:00:00Z",
    closes_at: null,
    quality_score: 70,
    ...overrides,
  };
}

const BASE = [
  job(1, {
    title: "Senior Backend Engineer",
    company: company(1),
    city: "Lagos",
    location_text: "Lagos, Nigeria",
    work_mode: "hybrid",
    seniority: "senior",
    salary: {
      min: "1200000.00",
      max: "1800000.00",
      currency: "NGN",
      period: "month",
      annual_min: "14400000.00",
      annual_max: "21600000.00",
    },
    skills: ["Python", "PostgreSQL"],
    is_synthetic: false,
    published_at: "2026-12-17T08:00:00Z",
    listed_at: "2026-12-17T08:00:00Z",
    closes_at: "2027-01-31T23:59:00Z",
  }),
  job(2, {
    title: "Frontend Engineer",
    company: company(1),
    work_mode: "remote",
    country_code: null,
    skills: ["React"],
    published_at: "2026-12-18T08:00:00Z",
    listed_at: "2026-12-18T08:00:00Z",
  }),
  job(3, { title: "Data Analyst", job_function: "data", status: "closed", skills: ["SQL"] }),
  job(4, { title: "DevOps Engineer", work_mode: "remote", country_code: null, published_at: null }),
];
const FILLER = Array.from({ length: 21 }, (_, i) =>
  job(10 + i, { title: `Platform Engineer ${i + 1}` }),
);
export const JOBS = [...BASE, ...FILLER];

export function detail(summary) {
  return {
    ...summary,
    description: `${summary.title}: build and run services. Fictional test listing.`,
    responsibilities: ["Build services"],
    required_qualifications: ["3+ years of experience"],
    preferred_qualifications: [],
    apply_url: summary.status === "closed" ? null : `https://jobs.example.com/apply/${summary.id}`,
    listings: [
      {
        source_key: "example_board",
        source_name: "Example Board",
        original_url: `https://jobs.example.com/apply/${summary.id}`,
        external_job_id: summary.id,
        source_published_at: summary.published_at,
        first_seen_at: summary.listed_at,
        last_seen_at: NOW,
        missing_since: null,
        attribution: "Listing via Example Board (test data)",
        attribution_url: "https://jobs.example.com",
        structured_data_allowed: true,
      },
    ],
    field_provenance: {},
    classifier_version: "test",
    quality_flags: [],
    first_seen_at: summary.listed_at,
    last_verified_at: NOW,
    closed_at: summary.status === "closed" ? "2026-12-15T00:00:00Z" : null,
    closed_reason: summary.status === "closed" ? "delisted" : null,
  };
}

export function account(email) {
  return {
    id: "00000000-0000-4000-a000-000000000001",
    email,
    email_verified: false,
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    last_login_at: NOW,
    identities: [{ provider: "email", verified: false, linked_at: "2026-12-01T00:00:00Z", email }],
  };
}

export function profile() {
  return {
    display_name: "Ada Example",
    headline: null,
    summary: null,
    country_code: "NG",
    years_experience: 5,
    education_level: null,
    skills: ["Python"],
    industries: [],
    preferred_locations: [],
    profile_urls: [],
    updated_at: NOW,
  };
}

export function matching(status = "current") {
  return { status, computed_at: status === "current" ? NOW : null, model_version: "match-test" };
}

export function preference(id, body, { isDefault = false, version = 1 } = {}) {
  return {
    id,
    name: body.name ?? "Default",
    is_default: isDefault,
    is_active: body.is_active ?? true,
    version,
    criteria: { schema_version: 1, ...(body.criteria ?? {}) },
    notifications: {
      include_in_alerts: true,
      min_score: null,
      job_functions: [],
      ...(body.notifications ?? {}),
    },
    matching: matching("current"),
    created_at: NOW,
    updated_at: NOW,
  };
}

export function recommendation(summary, score) {
  return {
    job: summary,
    score,
    category: score >= 75 ? "strong" : score >= 50 ? "partial" : "weak",
    summary: "Fits most of what you asked for.",
    matched: ["Title matches “Engineer”"],
    unmatched: [],
    missing_information: ["Salary not stated"],
    first_matched_at: NOW,
    computed_at: NOW,
    previous_score: null,
    score_changed_at: null,
  };
}

export function matchDetail(summary, preferenceId) {
  return {
    job: summary,
    preference_id: preferenceId,
    evaluation: {
      score: 88,
      category: "strong",
      summary: "Fits most of what you asked for.",
      matched: ["Title matches “Engineer”"],
      partially_matched: [],
      unmatched: [],
      missing_information: [],
      hard_constraints_failed: [],
    },
    stored: {
      score: 88,
      category: "strong",
      model_version: "match-test",
      is_current: true,
      first_matched_at: NOW,
      computed_at: NOW,
      previous_score: null,
      score_changed_at: null,
    },
  };
}

export function alertSettings(overrides = {}) {
  return {
    enabled: false,
    frequency: "immediate",
    min_score: 50,
    max_per_day: 10,
    quiet_hours_start: null,
    quiet_hours_end: null,
    timezone: "UTC",
    paused_until: null,
    digest_time: "09:00",
    defaults: ["frequency", "min_score", "max_per_day", "timezone"],
    ...overrides,
  };
}

export function notification(n, kind = "new_match", changes = []) {
  return {
    id: `00000000-0000-4000-b000-${pad(n)}`,
    job_id: jobId(1),
    job_title: "Senior Backend Engineer",
    company: "Example Payments Ltd",
    kind,
    changes,
    score: 88,
    status: "sent",
    status_reason: "delivered",
    created_at: NOW,
    scheduled_at: NOW,
    sent_at: NOW,
    read_at: null,
  };
}

export function telegramStatus(linked) {
  return linked
    ? {
        configured: true,
        linked: true,
        username: "ada_example",
        linked_at: NOW,
        channel_status: "active",
        channel_status_reason: null,
        pending_link_expires_at: null,
      }
    : {
        configured: true,
        linked: false,
        username: null,
        linked_at: null,
        channel_status: null,
        channel_status_reason: null,
        pending_link_expires_at: null,
      };
}
