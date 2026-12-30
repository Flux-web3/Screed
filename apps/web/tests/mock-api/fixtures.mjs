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
    visa_sponsorship: null,
    relocation_support: null,
    quality_score: 70,
    recruiting_since: null,
    open_confirmed_at: null,
    availability: overrides.status === "closed" ? "closed" : "active",
    ...overrides,
  };
}

const BASE = [
  job(1, {
    title: "Senior Backend Engineer",
    visa_sponsorship: "offered",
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
    source_credit: { name: "Example Board", url: "https://jobs.example.com" },
    remote_eligibility: {
      scope: "regions",
      countries: ["NG"],
      regions: ["europe"],
      summary: "Only for candidates in Europe, Nigeria",
    },
    published_at: "2026-12-18T08:00:00Z",
    listed_at: "2026-12-18T08:00:00Z",
  }),
  job(3, { title: "Data Analyst", job_function: "data", status: "closed", skills: ["SQL"] }),
  job(4, { title: "DevOps Engineer", work_mode: "remote", country_code: null }),
];
const FILLER = Array.from({ length: 21 }, (_, i) =>
  job(10 + i, { title: `Platform Engineer ${i + 1}` }),
);
export const JOBS = [...BASE, ...FILLER];
/** Known by their own page and to whoever saved them, but offered nowhere. */
export const PAST = [
  job(90, {
    title: "Archivist",
    published_at: "2026-11-10T08:00:00Z",
    listed_at: "2026-11-10T08:00:00Z",
    availability: "aged_out",
    is_synthetic: false,
  }),
  job(91, {
    title: "Curator",
    published_at: null,
    availability: "undated",
    is_synthetic: false,
  }),
  // What an employer once confirmed, about jobs that are no longer offered.
  job(93, {
    title: "Bookbinder",
    published_at: null,
    recruiting_since: "2026-11-05T08:00:00Z",
    open_confirmed_at: "2026-11-06T08:00:00Z",
    availability: "aged_out",
    is_synthetic: false,
  }),
  job(94, {
    title: "Conservator",
    published_at: "2026-10-01T08:00:00Z",
    recruiting_since: "2026-12-15T08:00:00Z",
    status: "closed",
    is_synthetic: false,
  }),
  job(95, {
    title: "Registrar",
    published_at: "2026-09-01T08:00:00Z",
    recruiting_since: "2026-11-05T08:00:00Z",
    availability: "aged_out",
    is_synthetic: false,
  }),
];
/** An old advert whose employer started recruiting again. */
export const AGAIN = job(92, {
  title: "Librarian",
  published_at: "2026-10-01T08:00:00Z",
  recruiting_since: "2026-12-15T08:00:00Z",
  open_confirmed_at: "2026-12-16T08:00:00Z",
  listed_at: "2026-10-01T08:00:00Z",
  is_synthetic: false,
});
export const findJob = (id) => [...JOBS, ...PAST, AGAIN].find((j) => j.id === id);
/** First published at most so many days before `NOW`. */
export const postedWithin = (job, days) =>
  !days || Date.parse(NOW) - Date.parse(job.published_at) <= days * 86_400_000;

export function detail(summary) {
  return {
    ...summary,
    description: `${summary.title}: build and run services. Fictional test listing.`,
    description_is_extract: summary.title === "Platform Engineer 1",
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
        follow_links: summary.title === "DevOps Engineer",
        structured_data_allowed: true,
      },
    ],
    field_provenance: summary.visa_sponsorship
      ? { visa_sponsorship: { origin: "extracted", text: "Visa sponsorship is available" } }
      : {},
    classifier_version: "test",
    quality_flags: [],
    first_seen_at: summary.listed_at,
    last_verified_at: NOW,
    closed_at: summary.status === "closed" ? "2026-12-15T00:00:00Z" : null,
    closed_reason: summary.status === "closed" ? "delisted" : null,
    reopened_at: null,
    earlier_posting_closed_at: summary.title === "DevOps Engineer" ? "2026-11-03T00:00:00Z" : null,
  };
}

/** Created from Telegram in the Mini App: no email and no password. */
export const TELEGRAM_ACCOUNT = "telegram@example.com";

/** The only account the mock API lets see the owner's dashboard. */
export const OWNER_ACCOUNT = "owner@example.com";

export function account(email) {
  if (email === TELEGRAM_ACCOUNT) {
    return {
      id: "00000000-0000-4000-a000-000000000002",
      email: null,
      email_verified: false,
      status: "active",
      created_at: "2026-12-01T00:00:00Z",
      last_login_at: NOW,
      roles: [],
      has_password: false,
      identities: [
        { provider: "telegram", verified: true, linked_at: "2026-12-01T00:00:00Z", email: null },
      ],
    };
  }
  return {
    id: "00000000-0000-4000-a000-000000000001",
    email,
    email_verified: false,
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    last_login_at: NOW,
    roles: email === OWNER_ACCOUNT ? ["owner"] : [],
    has_password: true,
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
    education: {
      level: "bachelor",
      status: "unknown",
      asks: "The advert asks for a bachelor's degree",
      message: "Your profile lists no education to compare with",
      quote: "B.Sc in any field",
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
    quiet_hours_start: null,
    quiet_hours_end: null,
    timezone: "UTC",
    paused_until: null,
    digest_time: "09:00",
    reminders_enabled: true,
    defaults: ["frequency", "min_score", "timezone"],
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

// --- admin diagnostics (operator console e2e only; all synthetic) ---------------------
export const ADMIN_TOKEN = "mock-admin-token-0123456789";

const requirement = (required, detail) => ({ required, detail });
function readinessRow(key, overrides = {}) {
  return {
    source_key: key,
    display_name: key,
    provider_family: "greenhouse",
    source_kind: "live",
    classification: "employer ATS board",
    review_reference: "docs/SOURCES.md",
    authorization_status: "pending_review",
    is_enabled: false,
    disabled_reason: null,
    registered: true,
    synced: true,
    runnable: false,
    readiness_state: "awaiting_approval",
    blockers: [
      { code: "source_not_approved", detail: "Not approved in code." },
      { code: "evidence_required", detail: "Written employer permission." },
    ],
    credentials: { required: [], configured: null },
    requirements: {
      commercial_use: requirement("unknown", "Not documented."),
      employer_permission: requirement("yes", "Each employer must agree."),
      attribution: requirement("unknown", "Not documented."),
      application_link: requirement("yes", "Link to the employer's posting."),
    },
    structured_data_allowed: "unknown",
    geography: null,
    country_basis: "none",
    rate_limits: "Not documented.",
    min_run_interval_seconds: 3600,
    evidence_required: ["Written employer permission."],
    last_success_at: null,
    last_failure_at: null,
    latest_failure: null,
    health_status: null,
    ...overrides,
  };
}

export const READINESS = [
  readinessRow("adzuna-za", {
    provider_family: "adzuna",
    credentials: { required: ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"], configured: false },
    blockers: [
      { code: "source_not_approved", detail: "Not approved in code." },
      { code: "credentials_missing", detail: "Credentials are not configured." },
    ],
    requirements: {
      commercial_use: requirement("yes", "Commercial licence required."),
      employer_permission: requirement("not_applicable", "Aggregator."),
      attribution: requirement("yes", "Per-advert label."),
      application_link: requirement("yes", "Use redirect_url."),
    },
  }),
  readinessRow("fixture_board_a", {
    provider_family: "fixture",
    source_kind: "fixture",
    authorization_status: "fixture",
    is_enabled: true,
    readiness_state: "synthetic_fixture",
    blockers: [],
  }),
  readinessRow("jobicy", {
    provider_family: "jobicy",
    geography: "Remote roles; jobGeo is a region label",
  }),
  ...Array.from({ length: 27 }, (_, i) =>
    readinessRow(`greenhouse-board${String(i + 1).padStart(2, "0")}`),
  ),
];

const catalogueRow = (key, overrides) => ({
  key,
  name: key,
  url: `https://${key}.example`,
  category: "global_remote",
  coverage: "Remote jobs",
  access: "JSON API",
  cost: "Free",
  authentication: "None",
  attribution: "Credit with a link",
  apply_link: "The board's own page",
  retention: "Not stated",
  finding: "Job boards may show the jobs.",
  alternative: "Candidates add the vacancy themselves",
  evidence: null,
  reviewed_on: "2026-12-24",
  permission: "permitted",
  stage: 8,
  stage_label: "Verified in production",
  approved: true,
  sources: [],
  ...overrides,
});

export const SOURCE_CATALOGUE = [
  catalogueRow("jobicy", {
    sources: [
      {
        source_key: "jobicy",
        is_enabled: true,
        disabled_reason: null,
        last_success_at: "2026-12-24T01:43:00Z",
        last_failure_at: null,
        last_error_summary: null,
        runs: 2,
        fetched: 1590,
        inserted: 1563,
        updated: 12,
        rejected: 3,
        expired: 41,
      },
    ],
  }),
  catalogueRow("jobberman", {
    category: "africa",
    permission: "prohibited",
    finding: "Terms forbid automated extraction.",
    evidence: "https://jobberman.example/terms",
    stage: 4,
    stage_label: "Access and permitted use assessed",
    approved: false,
  }),
];

const scope = (fixture) => ({
  source_key: null,
  include_closed: false,
  excluded_listings: { fixture_source_listings: fixture, synthetic_job_listings: 0 },
});

export const COVERAGE_NOT_MEASURABLE = {
  generated_at: "2026-12-19T09:00:00Z",
  scope: scope(24),
  measurable: false,
  reason:
    "No listings from a live source are stored in this scope, so coverage cannot be measured yet. This is not evidence that a market has no jobs.",
  totals: null,
  by_source: null,
  countries: null,
  country_by_source: null,
  distributions: null,
  freshness: null,
  completeness: null,
};

const cell = (count, listings) => ({ count, share: listings ? count / listings : null });
export const COVERAGE = {
  generated_at: "2026-12-19T09:00:00Z",
  scope: scope(24),
  measurable: true,
  reason: null,
  warnings: ["lever-acme has stored listings but no successful run"],
  totals: { listings: 5, jobs: 4, sources: 2, jobs_with_multiple_listings: 1 },
  by_source: [
    {
      source_key: "greenhouse-examplecorp",
      listings: 2,
      jobs: 2,
      last_success_at: "2026-12-19T08:00:00Z",
      has_successful_run: true,
    },
    {
      source_key: "lever-acme",
      listings: 3,
      jobs: 3,
      last_success_at: null,
      has_successful_run: false,
    },
  ],
  countries: {
    known: [
      { country: "GH", jobs: 1, listings: 1 },
      { country: "ZA", jobs: 1, listings: 1 },
    ],
    unknown: { jobs: 2, listings: 3 },
    known_country_jobs_share: 0.5,
  },
  country_by_source: [
    { source_key: "greenhouse-examplecorp", country: null, listings: 2 },
    { source_key: "lever-acme", country: "GH", listings: 1 },
  ],
  distributions: {
    work_mode: {
      values: [{ value: "hybrid", jobs: 1, source_declared: 1, rule_derived: 0, no_provenance: 0 }],
      unknown_jobs: 3,
    },
    job_function: { values: [], unknown_jobs: 4 },
    employment_type: {
      values: [
        { value: "full_time", jobs: 2, source_declared: 1, rule_derived: 1, no_provenance: 0 },
      ],
      unknown_jobs: 2,
    },
  },
  freshness: {
    published_at_jobs: {
      missing: 1,
      in_future: 0,
      days_0_7: 2,
      days_8_30: 1,
      days_31_90: 0,
      over_90_days: 0,
    },
    last_seen_listings: {
      within_1_day: 5,
      days_1_7: 0,
      days_7_30: 0,
      over_30_days: 0,
      marked_missing: 0,
    },
  },
  markets: {
    jobs: 24,
    nigeria: { count: 6, share: 0.25 },
    africa: { count: 12, share: 0.5 },
    africa_remote: { count: 3, share: 0.125 },
    global_remote: { count: 0, share: 0 },
    remote_any: { count: 5, share: 0.2083 },
    salary_disclosed: { count: 9, share: 0.375 },
    possibly_stale: { count: 1, share: 0.0417 },
    gaps: ["no live global remote jobs in scope"],
  },
  completeness: [
    {
      source_key: "greenhouse-examplecorp",
      listings: 2,
      missing_country: cell(2, 2),
      missing_location: cell(0, 2),
      missing_salary: cell(2, 2),
      missing_published_at: cell(0, 2),
      missing_work_mode: cell(2, 2),
      missing_employment_type: cell(2, 2),
      missing_job_function: cell(2, 2),
    },
  ],
};

export const QUALITY = {
  generated_at: "2026-12-19T09:00:00Z",
  window_days: 30,
  since: "2026-11-19T09:00:00Z",
  include_synthetic: false,
  sources: [
    {
      source_key: "greenhouse-examplecorp",
      source_kind: "live",
      synthetic: false,
      last_success_at: "2026-12-19T08:00:00Z",
      last_failure_at: "2026-12-18T08:00:00Z",
      last_problem_at: "2026-12-18T08:00:00Z",
      runs: 2,
      succeeded: 1,
      partial: 0,
      failed: 1,
      running: 0,
      fetched: 3,
      accepted: 2,
      rejected: 1,
      duplicates_in_run: 0,
      merged_across_sources: 0,
      rejections_by_reason: { invalid_url: 1 },
      rejections_recorded: 1,
      rejection_reasons_complete: true,
    },
  ],
};

export const RUNS = Array.from({ length: 30 }, (_, i) => ({
  id: `00000000-0000-4000-d000-${String(i + 1).padStart(12, "0")}`,
  source_key: "greenhouse-examplecorp",
  status: i % 10 === 0 ? "failed" : "succeeded",
  trigger: "schedule",
  started_at: new Date(Date.UTC(2026, 11, 19, 8) - i * 3_600_000).toISOString(),
  finished_at: null,
  fetched_count: 3,
  accepted_count: i % 10 === 0 ? 0 : 2,
  rejected_count: i % 10 === 0 ? 0 : 1,
  inserted_count: 0,
  duplicate_count: 0,
  error_code: i % 10 === 0 ? "upstream_error" : null,
  error_summary: i % 10 === 0 ? "HTTP 500 from provider" : null,
}));

const dupJob = (id, source, extra = {}) => ({
  id,
  title: "Data Analyst",
  company_id: "00000000-0000-4000-c000-000000000001",
  company_name: "Acme Analytics",
  country_code: "NG",
  city: "Lagos",
  work_mode: "on_site",
  employment_type: "full_time",
  seniority: "mid",
  status: "open",
  closed_reason: null,
  quality_score: 72,
  published_at: "2026-12-10T09:00:00Z",
  first_seen_at: "2026-12-10T10:00:00Z",
  is_synthetic: false,
  sources: [source],
  ...extra,
});

export const DUPLICATE = {
  id: "00000000-0000-4000-e000-000000000001",
  confidence: 95,
  evidence: {
    title_key: "data analyst",
    signals: ["same_country", "same_city", "published_within_7_days"],
    description_similarity: 0.91,
    suggested_canonical_job_id: "00000000-0000-4000-a000-0000000000d1",
  },
  status: "pending",
  detected_at: "2026-12-19T08:00:00Z",
  canonical_job_id: null,
  decided_by: null,
  decided_at: null,
  decision_note: null,
  job_a: dupJob("00000000-0000-4000-a000-0000000000d1", "greenhouse-acme"),
  job_b: dupJob("00000000-0000-4000-a000-0000000000d2", "adzuna-ng", { quality_score: 55 }),
};

/** The owner's numbers for `count` days that end on the last day; presses only on some of them. */
export function ownerDashboard(count, lastDay, presses) {
  const days = Array.from({ length: count }, (_, i) => {
    const day = new Date(Date.parse(lastDay) - (count - 1 - i) * 86_400_000);
    const clicks = presses ? (i % 3) * 2 : 0;
    return {
      day: day.toISOString().slice(0, 10),
      registered: i % 4,
      clicks,
      visitors: clicks / 2,
    };
  });
  const sum = (key) => days.reduce((total, day) => total + day[key], 0);
  const [first, second] = JOBS;
  const clicks = sum("clicks");
  const part = Math.ceil(clicks / 4);
  const row = (n) => ({ clicks: n, visitors: Math.ceil(n / 2) });
  return {
    generated_at: NOW,
    time_zone: "Africa/Lagos",
    first_day: days[0].day,
    last_day: days[count - 1].day,
    today: NOW.slice(0, 10),
    users: {
      total: 400,
      total_before: 400 - sum("registered"),
      registered: sum("registered"),
      registered_previous: 1,
    },
    clicks: {
      counted_since: presses ? "2026-11-20T08:00:00Z" : null,
      total: clicks,
      total_previous: presses && count < 5 ? 1 : null,
      visitors: sum("visitors"),
      jobs: clicks ? 2 : 0,
      by_source: clicks
        ? [
            { source_key: "board-a", name: "Board A", ...row(clicks - part) },
            { source_key: "board-b", name: "Board B", ...row(part) },
          ]
        : [],
      by_job: clicks
        ? [
            {
              job_id: first.id,
              title: first.title,
              company: first.company.name,
              ...row(clicks - part),
            },
            { job_id: second.id, title: second.title, company: null, ...row(part) },
          ]
        : [],
    },
    days,
  };
}

const CONTACT_LINKS = {
  email: (value) => `mailto:${value}`,
  whatsapp: (value) => `https://wa.me/${value.replace(/\D/g, "")}`,
  phone: (value) => `tel:${value.replace(/ /g, "")}`,
  telegram: (value) => `https://t.me/${value.replace("@", "")}`,
  other: (value) => value,
};
export const supportContact = (id, body) => ({
  id,
  ...body,
  href: CONTACT_LINKS[body.kind](body.value),
  updated_at: NOW,
});

/** The location filter: a few of the choices the real API offers. */
export function places(pref, count) {
  const option =
    (kind) =>
    ([value, label, name = label]) => ({
      value,
      label,
      name,
      kind,
      count: count(value),
      in_profile: [
        ...(pref.criteria.countries ?? []),
        ...(pref.criteria.remote_areas ?? []),
      ].includes(value),
    });
  const areas = [
    ["worldwide", "Worldwide"],
    ["emea", "EMEA"],
    ["africa", "Africa"],
    ["apac", "APAC"],
    ["unstated", "Location not stated"],
  ];
  const countries = [
    ["CI", "Côte d'Ivoire"],
    ["GH", "Ghana"],
    ["NG", "Nigeria"],
    ["GB", "UK", "United Kingdom"],
    ["US", "USA", "United States"],
  ];
  return { places: [...areas.map(option("area")), ...countries.map(option("country"))] };
}

export const ABUSE = {
  registrations: { last_hour: 1, last_24h: 4, last_7d: 9 },
  failed_sign_ins: { last_hour: 2, last_24h: 17, last_7d: 31 },
  registration_limit_per_hour: 10,
  rate_limit_scopes: [{ scope: "login", active_clients: 3, max_count: 5 }],
};
export const jobReports = () => [
  {
    job_id: jobId(1),
    title: "Backend Engineer",
    job_status: "open",
    reports: 2,
    reasons: ["expired", "scam"],
    last_reported_at: NOW,
  },
];
