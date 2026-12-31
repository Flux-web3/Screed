/**
 * Server-side API access (Server Components and route handlers only).
 * Authenticated requests are never cached; public catalogue reads may be
 * revalidated briefly because they carry no user data.
 */
import "server-only";

import { cookies, headers as requestHeaders } from "next/headers";

import { clientAddressHeaders } from "../bff";
import { apiBaseUrl, clientIpRelaySecret, trustProxyHeaders } from "../config";
import { SESSION_COOKIE } from "../session";
import { ApiError, errorFromBody } from "./errors";
import type {
  AccountOut,
  ApplicationAnalytics,
  ApplicationDetail,
  ApplicationOverview,
  OfferListItem,
  ApplicationPage,
  JobApplicationStatus,
  AlertSettingsOut,
  CompanySummary,
  JobDetail,
  JobPage,
  MatchDetail,
  NotificationPage,
  PreferenceOut,
  ProfileOut,
  PracticeSession,
  PracticeSessionDetail,
  PrepOverview,
  PrepPlan,
  PrepPlanDetail,
  ProfileOverview,
  StarAnswer,
  ProfileRecord,
  ProfileSkill,
  RecommendationPage,
  ResumeDetail,
  ResumeOut,
  HiddenJobPage,
  NotInterestedJobPage,
  ViewedJobPage,
  OwnerDashboard,
  SupportContactOut,
  SupportContactPublic,
  MatchPlaces,
  NewMatches,
  SavedJobPage,
  TelegramStatus,
  SavedSearchOut,
  ApplicationDocument,
  CareerDocument,
  CareerDocumentDetail,
} from "./types";
import type { CareerFit, Completeness, FitCounts, SkillGaps } from "../profile";

type Options = {
  method?: string;
  body?: unknown;
  /** Raw bytes sent as-is (resume upload); ``headers`` should set Content-Type. */
  rawBody?: ArrayBuffer;
  token?: string | null;
  revalidate?: number;
  headers?: Record<string, string>;
};

const IP = /^[0-9A-Fa-f:.]{2,45}$/;

/**
 * The browser's address as seen by the trusted proxy in front of this server,
 * forwarded so the API rate-limits per visitor rather than per web server.
 * Only the rightmost X-Forwarded-For entry (added by that proxy) is used;
 * without SCREED_TRUST_PROXY_HEADERS nothing is forwarded.
 */
async function forwardedFor(): Promise<string | null> {
  if (!trustProxyHeaders()) return null;
  try {
    const value = (await requestHeaders()).get("x-forwarded-for");
    const last = value?.split(",").pop()?.trim();
    return last && IP.test(last) ? last : null;
  } catch {
    return null; // outside a request (e.g. build time)
  }
}

export async function apiRequest(path: string, options: Options = {}): Promise<Response> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    // Correlates this call with the API's logs (echoed back as X-Request-ID).
    "X-Request-ID": `web-${crypto.randomUUID().replace(/-/g, "")}`,
    ...options.headers,
  };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  const init: RequestInit & { next?: { revalidate: number } } = {
    method: options.method ?? "GET",
    headers,
    body:
      options.rawBody !== undefined
        ? options.rawBody
        : options.body === undefined
          ? undefined
          : JSON.stringify(options.body),
  };
  if (options.token || options.revalidate === undefined || init.method !== "GET") {
    init.cache = "no-store";
    // Shared cached reads carry no per-visitor header (it would split the cache).
    Object.assign(headers, clientAddressHeaders(await forwardedFor(), clientIpRelaySecret()));
  } else {
    init.next = { revalidate: options.revalidate };
    // After a quiet time the cache still answers once with what it has, however old that
    // is. Jobs leave by their age, so the time is part of the key: nothing older than one
    // period is ever shown.
    headers["X-Cache-Period"] = String(Math.floor(Date.now() / 1000 / options.revalidate));
  }
  try {
    return await fetch(`${apiBaseUrl()}${path}`, init);
  } catch {
    // Network failure: never leak the internal API address to the client.
    throw new ApiError(
      503,
      "api_unreachable",
      "SCREED is unreachable right now. Please try again.",
    );
  }
}

export async function apiJson<T>(path: string, options: Options = {}): Promise<T> {
  const response = await apiRequest(path, options);
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }
  if (!response.ok) throw errorFromBody(response.status, body);
  return body as T;
}

export async function sessionToken(): Promise<string | null> {
  const store = await cookies();
  return store.get(SESSION_COOKIE)?.value ?? null;
}

// --- public catalogue -----------------------------------------------------------------

/** With a session, the jobs that user hid are left out and nothing is cached. */
export function searchJobs(query: URLSearchParams, token: string | null): Promise<JobPage> {
  const qs = query.toString();
  return apiJson<JobPage>(`/v1/jobs${qs ? `?${qs}` : ""}`, token ? { token } : { revalidate: 60 });
}

export function getJob(id: string): Promise<JobDetail> {
  return apiJson<JobDetail>(`/v1/jobs/${encodeURIComponent(id)}`, { revalidate: 60 });
}

export function getCompany(id: string, token: string | null): Promise<CompanySummary> {
  return apiJson<CompanySummary>(
    `/v1/companies/${encodeURIComponent(id)}`,
    token ? { token } : { revalidate: 300 },
  );
}

export type Capabilities = {
  email_delivery: "available" | "unavailable" | "development";
  telegram_bot: boolean;
  telegram_bot_username: string | null;
};

/** What the deployment can do; `null` when the API cannot be reached. */
export async function capabilities(): Promise<Capabilities | null> {
  try {
    return await apiJson<Capabilities>("/v1/capabilities", { revalidate: 60 });
  } catch {
    return null;
  }
}

// --- signed-in user (never cached) -------------------------------------------------------

async function authed<T>(path: string): Promise<T> {
  const token = await sessionToken();
  if (!token) throw new ApiError(401, "not_authenticated", "Please sign in to continue.");
  return apiJson<T>(path, { token });
}

/** Read afresh every time: a contact that is switched off is gone at once. */
export const getSupport = () => apiJson<SupportContactPublic[]>("/v1/support");

export const me = {
  account: () => authed<AccountOut>("/v1/me"),
  /** Refused with 404 unless the account has the owner's role. */
  ownerDashboard: (query: URLSearchParams) =>
    authed<OwnerDashboard>(`/v1/owner/dashboard?${query.toString()}`),
  supportContacts: () => authed<SupportContactOut[]>("/v1/owner/contacts"),
  profile: () => authed<ProfileOut>("/v1/me/profile"),
  preferences: () => authed<PreferenceOut[]>("/v1/me/preferences"),
  matchPlaces: (query: URLSearchParams) =>
    authed<MatchPlaces>(`/v1/me/recommendations/places?${query.toString()}`),
  newMatches: (query: URLSearchParams) =>
    authed<NewMatches>(`/v1/me/recommendations/new?${query.toString()}`),
  recommendations: (query: URLSearchParams) =>
    authed<RecommendationPage>(`/v1/me/recommendations?${query.toString()}`),
  saved: (query: URLSearchParams) => authed<SavedJobPage>(`/v1/me/saved-jobs?${query.toString()}`),
  /** The most recent 100 saved jobs, to mark them in other lists. */
  savedIds: () =>
    authed<SavedJobPage>("/v1/me/saved-jobs?limit=100")
      .then((page) => new Set(page.items.map((item) => item.job.id)))
      .catch(() => new Set<string>()),
  hidden: (query: URLSearchParams) =>
    authed<HiddenJobPage>(`/v1/me/hidden-jobs?${query.toString()}`),
  viewed: (query: URLSearchParams) =>
    authed<ViewedJobPage>(`/v1/me/viewed-jobs?${query.toString()}`),
  notInterested: (query: URLSearchParams) =>
    authed<NotInterestedJobPage>(`/v1/me/not-interested-jobs?${query.toString()}`),
  isNotInterested: (jobId: string) =>
    authed<{ not_interested: boolean }>(
      `/v1/me/not-interested-jobs/${encodeURIComponent(jobId)}`,
    ).then((state) => state.not_interested),
  isHidden: (jobId: string) =>
    authed<{ hidden: boolean }>(`/v1/me/hidden-jobs/${encodeURIComponent(jobId)}`).then(
      (state) => state.hidden,
    ),
  match: (jobId: string) => authed<MatchDetail>(`/v1/me/matches/${encodeURIComponent(jobId)}`),
  alertSettings: () => authed<AlertSettingsOut>("/v1/me/notifications/settings"),
  notifications: (query: URLSearchParams) =>
    authed<NotificationPage>(`/v1/me/notifications?${query.toString()}`),
  telegram: () => authed<TelegramStatus>("/v1/me/telegram"),
  savedSearches: () => authed<SavedSearchOut[]>("/v1/me/saved-searches"),
  applications: (query: URLSearchParams) =>
    authed<ApplicationPage>(`/v1/me/applications?${query.toString()}`),
  application: (id: string) =>
    authed<ApplicationDetail>(`/v1/me/applications/${encodeURIComponent(id)}`),
  offers: () => authed<OfferListItem[]>("/v1/me/applications/offers"),
  applicationOverview: () => authed<ApplicationOverview>("/v1/me/applications/overview"),
  interviews: () =>
    authed<ApplicationOverview["upcoming_interviews"]>("/v1/me/applications/interviews"),
  applicationAnalytics: (query: URLSearchParams) =>
    authed<ApplicationAnalytics>(`/v1/me/applications/analytics?${query.toString()}`),
  profileOverview: () => authed<ProfileOverview>("/v1/me/profile/overview"),
  profileRecords: (kind: string) =>
    authed<ProfileRecord[]>(`/v1/me/profile/${encodeURIComponent(kind)}`),
  skills: () => authed<ProfileSkill[]>("/v1/me/profile/skills"),
  resumes: () => authed<ResumeOut[]>("/v1/me/resumes"),
  resume: (id: string) => authed<ResumeDetail>(`/v1/me/resumes/${encodeURIComponent(id)}`),
  skillGaps: () => authed<SkillGaps>("/v1/me/skill-gaps"),
  careerFit: (jobId: string) =>
    authed<CareerFit>(`/v1/me/career-fit/jobs/${encodeURIComponent(jobId)}`),
  fitCounts: (jobIds: string[]) => {
    if (jobIds.length === 0) return Promise.resolve({} as FitCounts);
    const query = new URLSearchParams();
    for (const id of jobIds.slice(0, 50)) query.append("job_ids", id);
    return authed<FitCounts>(`/v1/me/career-fit?${query.toString()}`);
  },
  completeness: () => authed<Completeness>("/v1/me/profile/completeness"),
  prep: () => authed<PrepOverview>("/v1/me/prep"),
  prepPlan: (id: string) => authed<PrepPlanDetail>(`/v1/me/prep/plans/${encodeURIComponent(id)}`),
  prepPlansFor: (applicationId: string) =>
    authed<PrepPlan[]>(`/v1/me/prep/plans?application_id=${encodeURIComponent(applicationId)}`),
  starAnswers: (planId?: string) =>
    authed<StarAnswer[]>(
      `/v1/me/prep/answers${planId ? `?plan_id=${encodeURIComponent(planId)}` : ""}`,
    ),
  starAnswer: (id: string) => authed<StarAnswer>(`/v1/me/prep/answers/${encodeURIComponent(id)}`),
  documents: (applicationId?: string) =>
    authed<CareerDocument[]>(
      `/v1/me/documents${applicationId ? `?application_id=${encodeURIComponent(applicationId)}` : ""}`,
    ),
  document: (id: string) =>
    authed<CareerDocumentDetail>(`/v1/me/documents/${encodeURIComponent(id)}`),
  documentVersion: (id: string, versionId: string) =>
    authed<CareerDocumentDetail>(
      `/v1/me/documents/${encodeURIComponent(id)}/versions/${encodeURIComponent(versionId)}`,
    ),
  applicationDocuments: (applicationId: string) =>
    authed<ApplicationDocument[]>(
      `/v1/me/documents/applications/${encodeURIComponent(applicationId)}`,
    ),
  practiceSessions: () => authed<PracticeSession[]>("/v1/me/prep/practice"),
  practiceSession: (id: string) =>
    authed<PracticeSessionDetail>(`/v1/me/prep/practice/${encodeURIComponent(id)}`),
  applicationsForJobs: (jobIds: string[]) => {
    if (jobIds.length === 0) return Promise.resolve([] as JobApplicationStatus[]);
    const query = new URLSearchParams();
    for (const id of jobIds.slice(0, 100)) query.append("job_id", id);
    return authed<JobApplicationStatus[]>(`/v1/me/applications/by-job?${query.toString()}`);
  },
};
