/**
 * Started every two hours by the Vercel schedule "production-worker"
 * (vercel.json) to dispatch the GitHub Actions worker. On Vercel this is a
 * private function: its only trigger is the scheduler and it has no public URL.
 * Anywhere else (local, CI, previews) it answers 404 and does nothing.
 * Runbook: docs/WORKER_SCHEDULING.md.
 */
import { handleScheduledDispatch } from "@/lib/worker-dispatch";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export function POST(request: Request): Promise<Response> {
  return handleScheduledDispatch(request.headers);
}
