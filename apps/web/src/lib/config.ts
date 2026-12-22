/**
 * Server-side configuration. Nothing here is a secret: the browser never
 * receives an API credential or the Telegram bot token, and the web app has no
 * database access (it only calls the SCREED API).
 */

/** Base URL of the SCREED API as reached from the Next.js server. */
export function apiBaseUrl(): string {
  return (process.env.SCREED_API_URL || "http://localhost:8000").replace(/\/+$/, "");
}

/** Public origin of this website, for canonical URLs and JSON-LD. */
export function siteUrl(): string {
  return (process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000").replace(/\/+$/, "");
}

/** Whether session cookies are marked Secure (always in production). */
export function secureCookies(): boolean {
  const explicit = process.env.SCREED_COOKIE_SECURE;
  if (explicit === "true" || explicit === "false") return explicit === "true";
  return process.env.NODE_ENV === "production";
}

/**
 * Whether this server runs behind exactly one trusted reverse proxy that sets
 * X-Forwarded-For (as on Vercel). Then the visitor's address is passed on to
 * the API, which must set API_TRUST_PROXY_HEADERS and be reachable only via
 * trusted hops for the address to be meaningful.
 */
/**
 * Shared with the API (API_CLIENT_IP_RELAY_SECRET): lets this server name the
 * visitor's address when the API sits behind another proxy. Server-only.
 */
export function clientIpRelaySecret(): string | null {
  return process.env.SCREED_CLIENT_IP_RELAY_SECRET || null;
}

export function trustProxyHeaders(): boolean {
  return process.env.SCREED_TRUST_PROXY_HEADERS === "true";
}

/** The origin of NEXT_PUBLIC_SITE_URL when it is set (else null). */
export function configuredSiteOrigin(): string | null {
  const value = process.env.NEXT_PUBLIC_SITE_URL;
  if (!value) return null;
  try {
    return new URL(value).origin;
  } catch {
    return null;
  }
}

type Env = Record<string, string | undefined>;

/**
 * Configuration that is unsafe for a production deployment. Names variables,
 * never values. `next start` refuses to serve while this is non-empty
 * (src/instrumentation.ts) unless SCREED_LOCAL_TEST_MODE=true, an explicit
 * opt-in used only by the local/CI browser tests, which run over plain http.
 */
export function productionConfigProblems(env: Env): string[] {
  if (env.NODE_ENV !== "production" || env.SCREED_LOCAL_TEST_MODE === "true") return [];
  const problems: string[] = [];
  const site = env.NEXT_PUBLIC_SITE_URL;
  if (!site || !site.startsWith("https://")) {
    problems.push("NEXT_PUBLIC_SITE_URL must be the https:// public origin");
  }
  if (!env.SCREED_API_URL) problems.push("SCREED_API_URL is required");
  if (env.SCREED_COOKIE_SECURE === "false") {
    problems.push("SCREED_COOKIE_SECURE must not be false in production");
  }
  const relay = env.SCREED_CLIENT_IP_RELAY_SECRET;
  if (relay !== undefined && relay !== "" && relay.length < 32) {
    problems.push("SCREED_CLIENT_IP_RELAY_SECRET must be at least 32 characters when set");
  }
  return problems;
}
