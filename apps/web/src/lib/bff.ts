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
const AUTHENTICATED_WRITE = [
  /^auth\/email-verification\/request$/,
  /^auth\/logout-all$/,
  /^jobs\/[0-9a-f-]{36}\/report$/,
];
/** Work for visitors too, but the API is told who a signed-in user is. */
const OPTIONAL_WRITE = [/^jobs\/[0-9a-f-]{36}\/clicks$/];
/** The account's own data, and what the API lets the owner edit. */
const PRIVATE = /^(me|owner\/contacts)(\/[A-Za-z0-9_-]+)*$/;

export type ProxyDecision =
  | { allowed: true; authenticated: boolean; session?: "optional" }
  | { allowed: false; status: 404 | 405 };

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
  if (method === "POST" && OPTIONAL_WRITE.some((r) => r.test(path))) {
    return { allowed: true, authenticated: false, session: "optional" };
  }
  return { allowed: false, status: PUBLIC_READ.some((r) => r.test(path)) ? 405 : 404 };
}

/**
 * Same-origin check for mutations. `Origin` must be one of the allowed origins
 * (or `Sec-Fetch-Site: same-origin` when a browser omits Origin), and the
 * custom CSRF header must be present.
 */
export function csrfOk(method: string, headers: Headers, allowed: string | string[]): boolean {
  if (method === "GET" || method === "HEAD" || method === "OPTIONS") return true;
  if (headers.get(CSRF_HEADER) !== "1") return false;
  const origin = headers.get("origin");
  const origins = Array.isArray(allowed) ? allowed : [allowed];
  if (origin) return origins.includes(origin);
  return headers.get("sec-fetch-site") === "same-origin";
}

/**
 * The request's public origin. Forwarded headers (`X-Forwarded-Host`,
 * `X-Forwarded-Proto`) are honoured only behind a trusted proxy
 * (SCREED_TRUST_PROXY_HEADERS); otherwise any client could choose the origin
 * this server believes it has.
 */
export function requestOrigin(url: string, headers: Headers, trustProxy = false): string {
  const parsed = new URL(url);
  const forwardedHost = trustProxy ? headers.get("x-forwarded-host") : null;
  const forwardedProto = trustProxy ? headers.get("x-forwarded-proto") : null;
  const host = forwardedHost || headers.get("host") || parsed.host;
  const proto = forwardedProto || parsed.protocol.replace(":", "");
  return `${proto.split(",")[0]!.trim()}://${host.split(",")[0]!.trim()}`;
}

/**
 * Headers naming the visitor for the API's per-client limits. X-Forwarded-For
 * works when the API sees this server directly; behind another proxy (for
 * example a public API URL) the API only trusts the address when the shared
 * relay secret accompanies it.
 */
export function clientAddressHeaders(
  client: string | null,
  relaySecret: string | null,
): Record<string, string> {
  if (!client) return {};
  const headers: Record<string, string> = { "X-Forwarded-For": client };
  if (relaySecret) {
    headers["X-Screed-Client-IP"] = client;
    headers["X-Screed-Relay-Secret"] = relaySecret;
  }
  return headers;
}
