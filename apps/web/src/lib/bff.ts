/**
 * Backend-for-frontend rules (pure functions, unit-tested).
 *
 * The browser calls `/api/proxy/<path>`; the route handler adds the session
 * token from the HttpOnly cookie and forwards to `<API>/v1/<path>`. Only the
 * paths below are reachable, admin endpoints never are, and every state-changing
 * request must be same-origin and carry the `X-Screed-CSRF: 1` header (a header
 * a cross-site form cannot set).
 */

export const CSRF_HEADER = "x-screed-csrf";

const PUBLIC_READ = [
  /^jobs$/,
  /^jobs\/[0-9a-f-]{36}$/,
  /^companies$/,
  /^companies\/[0-9a-f-]{36}$/,
  /^sources$/,
];
const PUBLIC_WRITE = [
  /^auth\/password-reset\/(request|confirm)$/,
  /^auth\/email-verification\/confirm$/,
];
const AUTHENTICATED_WRITE = [/^auth\/email-verification\/request$/, /^auth\/logout-all$/];
const PRIVATE = /^me(\/[A-Za-z0-9_-]+)*$/;

export type ProxyDecision =
  { allowed: true; authenticated: boolean } | { allowed: false; status: 404 | 405 };

export function proxyDecision(segments: string[], method: string): ProxyDecision {
  if (segments.some((s) => !s || s === "." || s === ".." || s.includes("%"))) {
    return { allowed: false, status: 404 };
  }
  const path = segments.join("/");
  const write = method !== "GET" && method !== "HEAD";
  if (PRIVATE.test(path)) return { allowed: true, authenticated: true };
  if (!write && PUBLIC_READ.some((r) => r.test(path)))
    return { allowed: true, authenticated: false };
  if (method === "POST" && AUTHENTICATED_WRITE.some((r) => r.test(path))) {
    return { allowed: true, authenticated: true };
  }
  if (method === "POST" && PUBLIC_WRITE.some((r) => r.test(path))) {
    return { allowed: true, authenticated: false };
  }
  return { allowed: false, status: PUBLIC_READ.some((r) => r.test(path)) ? 405 : 404 };
}

/**
 * Same-origin check for mutations. `Origin` must match the request's own
 * origin (or `Sec-Fetch-Site: same-origin` when a browser omits Origin), and
 * the custom CSRF header must be present.
 */
export function csrfOk(method: string, headers: Headers, requestOrigin: string): boolean {
  if (method === "GET" || method === "HEAD" || method === "OPTIONS") return true;
  if (headers.get(CSRF_HEADER) !== "1") return false;
  const origin = headers.get("origin");
  if (origin) return origin === requestOrigin;
  return headers.get("sec-fetch-site") === "same-origin";
}

/** The request's public origin, honouring a reverse proxy's forwarded headers. */
export function requestOrigin(url: string, headers: Headers): string {
  const parsed = new URL(url);
  const host = headers.get("x-forwarded-host") || headers.get("host") || parsed.host;
  const proto = headers.get("x-forwarded-proto") || parsed.protocol.replace(":", "");
  return `${proto.split(",")[0]!.trim()}://${host.split(",")[0]!.trim()}`;
}
