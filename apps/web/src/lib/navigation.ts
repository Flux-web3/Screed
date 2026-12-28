const MAX_NEXT = 500;

/** Only same-site relative paths are accepted as post-login destinations
 *  (prevents open redirects such as `//evil.example` or `https://…`). */
export function safeNext(
  value: string | string[] | null | undefined,
  fallback = "/dashboard",
): string {
  const next = Array.isArray(value) ? value[0] : value;
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\"))
    return fallback;
  if (/[\u0000-\u001f]/.test(next) || next.startsWith("/api/")) return fallback;
  return next.slice(0, MAX_NEXT);
}

/** The page's address with its query. An address too long to return to comes back without it. */
export function withQuery(
  path: string,
  params: Record<string, string | string[] | undefined> = {},
): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params))
    for (const one of [value ?? []].flat()) query.append(key, one);
  const address = query.size ? `${path}?${query}` : path;
  return address.length <= MAX_NEXT ? address : path;
}
