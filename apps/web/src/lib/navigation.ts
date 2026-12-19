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
  return next.slice(0, 500);
}
