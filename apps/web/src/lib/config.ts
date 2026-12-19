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
 * X-Forwarded-For (as on Render). Then the visitor's address is passed on to
 * the API, which must set API_TRUST_PROXY_HEADERS and be reachable only via
 * trusted hops for the address to be meaningful.
 */
export function trustProxyHeaders(): boolean {
  return process.env.SCREED_TRUST_PROXY_HEADERS === "true";
}
