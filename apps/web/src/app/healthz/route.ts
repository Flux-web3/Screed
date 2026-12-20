/**
 * Web liveness for the host's health check. Deliberately calls nothing: using a
 * page that fetches from the API (such as "/") as the health path would send the
 * API a request on every check, keeping the API and its database awake (free-tier
 * hours) and reporting the web server unhealthy whenever the API is.
 *
 * `commit` (from Render's RENDER_GIT_COMMIT, or SCREED_RELEASE_COMMIT) lets a deploy
 * confirm which release is serving; the repository is public.
 */
export const dynamic = "force-dynamic";

function commit(): string | null {
  const value = process.env.RENDER_GIT_COMMIT || process.env.SCREED_RELEASE_COMMIT || "";
  return /^[0-9a-f]{7,40}$/i.test(value) ? value : null;
}

export function GET() {
  return Response.json(
    { status: "ok", service: "screed-web", commit: commit() },
    { headers: { "Cache-Control": "no-store" } },
  );
}
