/**
 * Web liveness for the host's health check. Deliberately calls nothing: using a
 * page that fetches from the API (such as "/") as the health path would send the
 * API a request on every check, keeping the API and its database awake (free-tier
 * hours) and reporting the web server unhealthy whenever the API is.
 *
 * `commit` (SCREED_RELEASE_COMMIT, set by the deploy workflow, else Vercel's VERCEL_GIT_COMMIT_SHA) lets a deploy
 * confirm which release is serving; the repository is public.
 */
export const dynamic = "force-dynamic";

function commit(): string | null {
  const value = process.env.SCREED_RELEASE_COMMIT || process.env.VERCEL_GIT_COMMIT_SHA || "";
  return /^[0-9a-f]{7,40}$/i.test(value) ? value : null;
}

export function GET() {
  return Response.json(
    { status: "ok", service: "screed-web", commit: commit() },
    { headers: { "Cache-Control": "no-store" } },
  );
}
