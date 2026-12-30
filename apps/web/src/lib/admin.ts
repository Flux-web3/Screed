/**
 * Operator console rules (pure functions, unit-tested).
 *
 * The console under /admin is read-only and OFF unless SCREED_ADMIN_UI_ENABLED
 * is "true". It holds no admin credential of its own: the operator signs in
 * with the API's ADMIN_API_TOKEN, which the web server checks against the API
 * and then keeps only in an HttpOnly, SameSite=Strict cookie scoped to /admin.
 * The API remains the only authority; the public BFF proxy never forwards
 * admin paths (bff.ts).
 */
import { secureCookies } from "./config";

export const ADMIN_COOKIE = "screed_admin";
/** An operator session lasts at most this long, then the token is asked for again. */
export const ADMIN_SESSION_SECONDS = 8 * 60 * 60;

type Env = Record<string, string | undefined>;

export function adminUiEnabled(env: Env = process.env): boolean {
  return env.SCREED_ADMIN_UI_ENABLED === "true";
}

/** A plausible bearer token: printable ASCII, no whitespace, bounded length. */
export function plausibleAdminToken(value: unknown): value is string {
  return typeof value === "string" && /^[\x21-\x7e]{16,512}$/.test(value);
}

export type AdminCookieOptions = {
  httpOnly: true;
  secure: boolean;
  sameSite: "strict";
  path: "/admin";
  maxAge: number;
};

export function adminCookieOptions(maxAge = ADMIN_SESSION_SECONDS): AdminCookieOptions {
  return { httpOnly: true, secure: secureCookies(), sameSite: "strict", path: "/admin", maxAge };
}

// --- query building: only known filters reach the API --------------------------------

export type RawParams = Record<string, string | string[] | undefined>;

export const READINESS_STATES = [
  "synthetic_fixture",
  "not_registered",
  "rejected",
  "suspended",
  "awaiting_approval",
  "approved_blocked",
  "approved_disabled",
  "permission_open",
  "enabled_permission_open",
  "enabled",
] as const;
export const PROVIDER_FAMILIES = [
  "adzuna",
  "ashby",
  "breezy",
  "fixture",
  "greenhouse",
  "himalayas",
  "hotnigerianjobs",
  "jobicy",
  "jobsly",
  "lever",
  "myjobmag",
  "personio",
  "pinpoint",
  "platsbanken",
  "realworkfromanywhere",
  "recruitee",
  "remotefirstjobs",
  "remoteok",
  "smartrecruiters",
  "teamtailor",
  "usajobs",
  "web3career",
  "weworkremotely",
] as const;
/** Filters of the source catalogue: API value → what the operator reads. */
export const CATALOGUE_CATEGORIES: Record<string, string> = {
  web3_ai: "Web3, crypto and AI",
  global_remote: "Global and remote boards",
  africa: "African boards",
  country_public: "Country and public-sector sources",
  employer_systems: "Employer career systems",
  social_community: "Social and community",
};
export const CATALOGUE_PERMISSIONS: Record<string, string> = {
  permitted: "Permitted",
  permitted_with_key: "Permitted; needs a free key",
  employer_permission: "Each employer must agree",
  permission_needed: "Publisher must confirm or agree",
  terms_not_verified: "Terms not found or not readable",
  paid_licence: "Needs a paid licence",
  prohibited: "Terms forbid automated copying",
};
export const CATALOGUE_STAGES: Record<string, string> = {
  1: "Discovered",
  2: "Researched",
  3: "Public endpoint or feed verified",
  4: "Access and permitted use assessed",
  5: "Implementation complete",
  6: "Tests passed",
  7: "Enabled for automated ingestion",
  8: "Verified in production",
};
export const RUN_STATUSES = ["running", "succeeded", "partial", "failed"] as const;
export const PAGE_SIZE = 25;

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function oneOf<T extends string>(value: string | undefined, allowed: readonly T[]): T | undefined {
  return value !== undefined && (allowed as readonly string[]).includes(value)
    ? (value as T)
    : undefined;
}

/** Non-negative page offset (multiple of PAGE_SIZE), bounded. */
export function offsetParam(raw: RawParams): number {
  const value = Number(first(raw.offset));
  if (!Number.isInteger(value) || value < 0 || value > 100_000) return 0;
  return value - (value % PAGE_SIZE);
}

const SOURCE_KEY = /^[a-z0-9][a-z0-9_-]{0,79}$/;

export function sourceKeyParam(raw: RawParams): string | undefined {
  const value = first(raw.source_key)?.trim();
  return value && SOURCE_KEY.test(value) ? value : undefined;
}

export function readinessQuery(raw: RawParams): URLSearchParams {
  const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
  const state = oneOf(first(raw.state), READINESS_STATES);
  const family = oneOf(first(raw.family), PROVIDER_FAMILIES);
  const kind = oneOf(first(raw.kind), ["fixture", "live"] as const);
  const enabled = oneOf(first(raw.enabled), ["true", "false"] as const);
  if (state) query.set("state", state);
  if (family) query.set("family", family);
  if (kind) query.set("kind", kind);
  if (enabled) query.set("enabled", enabled);
  query.set("offset", String(offsetParam(raw)));
  return query;
}

export function catalogueQuery(raw: RawParams): URLSearchParams {
  const query = new URLSearchParams();
  const filters = {
    category: CATALOGUE_CATEGORIES,
    permission: CATALOGUE_PERMISSIONS,
    stage: CATALOGUE_STAGES,
  };
  for (const [name, allowed] of Object.entries(filters)) {
    const value = oneOf(first(raw[name]), Object.keys(allowed));
    if (value) query.set(name, value);
  }
  return query;
}

export function coverageQuery(raw: RawParams): URLSearchParams {
  const query = new URLSearchParams();
  const source = sourceKeyParam(raw);
  if (source) query.set("source_key", source);
  if (first(raw.include_closed) === "true") query.set("include_closed", "true");
  return query;
}

export function qualityQuery(raw: RawParams): URLSearchParams {
  const query = new URLSearchParams();
  const days = Number(first(raw.days));
  query.set("days", String(Number.isInteger(days) && days >= 1 && days <= 365 ? days : 30));
  const source = sourceKeyParam(raw);
  if (source) query.set("source_key", source);
  if (first(raw.include_synthetic) === "true") query.set("include_synthetic", "true");
  return query;
}

export function runsQuery(raw: RawParams): URLSearchParams {
  const query = new URLSearchParams({ limit: String(PAGE_SIZE + 1) });
  const status = oneOf(first(raw.status), RUN_STATUSES);
  const source = sourceKeyParam(raw);
  if (status) query.set("status", status);
  if (source) query.set("source_key", source);
  query.set("offset", String(offsetParam(raw)));
  return query;
}

/** Link to another page of the same filtered view. */
export function adminPageHref(path: string, query: URLSearchParams, offset: number): string {
  const next = new URLSearchParams(query);
  next.delete("limit");
  if (offset > 0) next.set("offset", String(offset));
  else next.delete("offset");
  const qs = next.toString();
  return qs ? `${path}?${qs}` : path;
}

/** A share as a percentage, or an em dash when it cannot be computed. Never invents a value. */
export function percent(share: number | null | undefined): string {
  return typeof share === "number" && Number.isFinite(share) ? `${(share * 100).toFixed(1)}%` : "—";
}

export function humanize(code: string): string {
  return code.replace(/_/g, " ");
}

/** How long something ran: "42 s", "3 min 5 s". */
export function tookText(started: string, finished: string | null): string {
  if (!finished) return "—";
  const seconds = Math.max(0, Math.round((Date.parse(finished) - Date.parse(started)) / 1000));
  return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}
