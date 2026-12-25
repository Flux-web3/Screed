/**
 * Asks GitHub to start the existing worker workflow (.github/workflows/worker.yml)
 * when the Vercel schedule fires. It starts a workflow run and nothing else: no
 * ingestion, no database, no Telegram.
 *
 * A trigger counts as dispatched only when GitHub has named the workflow run it
 * created. Vercel does not retry failed function targets, so an unclear answer
 * (timeout, 5xx) is resolved here: look for a run carrying this execution ID, and
 * only if there is none ask once more. Should two runs still be created, the
 * workflow's concurrency group and the task leases keep ingestion to one.
 *
 * GitHub access comes from Vercel Connect for each trigger (github-credential.ts).
 *
 * Runbook: docs/WORKER_SCHEDULING.md.
 */

import {
  getGitHubToken,
  isGitHubConnector,
  vercelIdentity,
  type Credential,
  type CredentialFailure,
} from "@/lib/github-credential";

/** Fixed in code, so no configuration mistake can point the token elsewhere. */
const WORKFLOW_API = "https://api.github.com/repos/Flux-web3/Screed/actions/workflows/worker.yml";
const RUN_PAGE = "https://github.com/Flux-web3/Screed/actions/runs";
const REF = "main";
const SCHEDULE_NAME = "production-worker";

const LOOKUP_TIMEOUT_MS = 5_000;
const DISPATCH_TIMEOUT_MS = 10_000;
/** Pauses before looking for a run after an unclear answer (GitHub lists it with a delay). */
const RECONCILE_DELAYS_MS = [2_000, 5_000];
const MAX_DISPATCHES = 2;
/** By then the next occurrence is due, so a delayed one is dropped instead of piling up. */
const STALE_AFTER_MS = 2 * 60 * 60 * 1000;

/** Same rule as EXECUTION_ID in apps/api/src/screed_api/worker/trigger.py. */
const EXECUTION_ID = /^[A-Za-z0-9_-]{1,100}$/;

export type Occurrence = { executionId: string; scheduledAt: Date };

export type Outcome =
  | "dispatched" // GitHub confirmed the new workflow run
  | "already_dispatched" // a run for this execution ID exists
  | "disabled" // SCREED_WORKER_TRIGGER_ENABLED is not "true"
  | "stale" // delivered too late; the next occurrence covers it
  | "not_configured" // no usable connector name
  | "credential_refused" // Vercel Connect will not issue a token until the owner acts
  | "credential_unavailable" // Vercel Connect gave no token, even when asked again
  | "rejected" // GitHub refused (credentials, permission, workflow)
  | "rate_limited" // GitHub asked to slow down
  | "unconfirmed"; // no confirmation even after a second attempt

const STATUS: Record<Outcome, number> = {
  dispatched: 200,
  already_dispatched: 200,
  // 5xx marks the run as failed in Vercel's execution history: without a
  // confirmed workflow run, no trigger may look successful there.
  disabled: 503,
  stale: 503,
  not_configured: 500,
  credential_refused: 502,
  credential_unavailable: 503,
  rejected: 502,
  rate_limited: 503,
  unconfirmed: 504,
};

export type Result = {
  outcome: Outcome;
  attempts: number;
  runId: number | null;
  /** Last HTTP status from GitHub, null when it never answered. */
  githubStatus: number | null;
  /** Why Vercel Connect gave no token, null when it did. */
  credential: CredentialFailure | null;
};

type Env = Record<string, string | undefined>;

export type Dependencies = {
  env: Env;
  fetch: typeof fetch;
  now: () => Date;
  sleep: (ms: number) => Promise<void>;
  log: (line: string) => void;
};

const defaults: Dependencies = {
  env: process.env,
  fetch: (input, init) => fetch(input, init),
  now: () => new Date(),
  sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  log: (line) => console.log(line),
};

/** The run's details from the scheduler's headers, or null if this is not such a run. */
export function parseOccurrence(headers: Headers): Occurrence | null {
  if (
    headers.get("ce-type") !== "com.vercel.schedule.v1beta" ||
    headers.get("ce-vssschedulename") !== SCHEDULE_NAME ||
    headers.get("ce-vssschedulesource") !== "static"
  ) {
    return null;
  }
  const executionId = headers.get("ce-id") ?? "";
  const scheduledAt = new Date(headers.get("ce-vssscheduledat") ?? "");
  if (!EXECUTION_ID.test(executionId) || Number.isNaN(scheduledAt.getTime())) return null;
  return { executionId, scheduledAt };
}

type Reply = { status: number; body: unknown; rateLimited: boolean };

/** One GitHub call. Null means no usable answer: timeout or network failure. */
async function call(
  deps: Dependencies,
  token: string,
  path: string,
  timeoutMs: number,
  payload?: unknown,
): Promise<Reply | null> {
  try {
    const response = await deps.fetch(`${WORKFLOW_API}${path}`, {
      method: payload === undefined ? "GET" : "POST",
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${token}`,
        "User-Agent": "worker-scheduler",
        "X-GitHub-Api-Version": "2022-11-28",
        ...(payload === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: payload === undefined ? undefined : JSON.stringify(payload),
      cache: "no-store",
      redirect: "error", // never carry the token to another address
      signal: AbortSignal.timeout(timeoutMs),
    });
    const body: unknown = await response.json().catch(() => null);
    // GitHub reports a rate limit as 429, or as 403 with one of these headers.
    const rateLimited =
      response.status === 429 ||
      (response.status === 403 &&
        (response.headers.has("retry-after") ||
          response.headers.get("x-ratelimit-remaining") === "0"));
    return { status: response.status, body, rateLimited };
  } catch {
    // The error is dropped on purpose: its text is not needed and is never logged.
    return null;
  }
}

/** GitHub calls of one trigger. A token GitHub refuses with 401 is replaced once. */
class GitHubSession {
  failure: CredentialFailure | null = null;
  private token = "";
  private replaced = false;

  constructor(
    private readonly deps: Dependencies,
    private readonly connector: string,
    private readonly identity: string,
  ) {}

  async open(): Promise<boolean> {
    return this.use(await getGitHubToken(this.connector, this.identity, this.deps));
  }

  async call(path: string, timeoutMs: number, payload?: unknown): Promise<Reply | null> {
    const reply = await call(this.deps, this.token, path, timeoutMs, payload);
    if (reply?.status !== 401 || this.replaced) return reply;
    this.replaced = true;
    // Repeating the call is safe: GitHub did nothing for a request it answered with 401.
    if (!(await this.open())) return reply;
    return call(this.deps, this.token, path, timeoutMs, payload);
  }

  private use(credential: Credential): boolean {
    if ("failure" in credential) {
      this.failure = credential.failure;
      return false;
    }
    this.token = credential.token;
    return true;
  }
}

function runId(value: unknown): number | null {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : null;
}

/** The run already created for this occurrence; `null` run when there is none. */
async function findRun(github: GitHubSession, occurrence: Occurrence) {
  const reply = await github.call("/runs?event=workflow_dispatch&per_page=50", LOOKUP_TIMEOUT_MS);
  const runs = (reply?.body as { workflow_runs?: unknown } | null)?.workflow_runs;
  if (reply?.status !== 200 || !Array.isArray(runs)) {
    return { status: reply?.status ?? null, run: null, rateLimited: reply?.rateLimited ?? false };
  }
  // Exactly the title worker.yml gives a run (`run-name`), so no ID matches inside another.
  const title = `Scheduled worker (Vercel schedule ${occurrence.executionId})`;
  const match = (runs as { id?: unknown; display_title?: unknown }[]).find(
    (run) => run?.display_title === title,
  );
  return { status: reply.status, run: runId(match?.id), rateLimited: false };
}

export async function dispatchWorker(
  occurrence: Occurrence,
  receivedAt: Date,
  identity: string,
  deps: Dependencies,
): Promise<Result> {
  const connector = deps.env.SCREED_WORKER_GITHUB_CONNECTOR?.trim() ?? "";
  const github = new GitHubSession(deps, connector, identity);
  const result = (
    outcome: Outcome,
    attempts = 0,
    githubStatus: number | null = null,
    run: number | null = null,
  ): Result => ({ outcome, attempts, githubStatus, runId: run, credential: github.failure });
  /** GitHub said no: name the credential as the cause when Connect would not replace it. */
  const refused = (attempts: number, status: number | null, rateLimited: boolean) => {
    if (rateLimited) return result("rate_limited", attempts, status);
    if (status === 401 && github.failure) return withoutToken(attempts, status);
    return result("rejected", attempts, status);
  };
  const withoutToken = (attempts = 0, status: number | null = null) =>
    result(
      github.failure?.kind === "refused" ? "credential_refused" : "credential_unavailable",
      attempts,
      status,
    );

  if (deps.env.SCREED_WORKER_TRIGGER_ENABLED !== "true") return result("disabled");
  if (receivedAt.getTime() - occurrence.scheduledAt.getTime() > STALE_AFTER_MS) {
    return result("stale");
  }
  if (!isGitHubConnector(connector)) return result("not_configured");
  if (!(await github.open())) return withoutToken();

  // Vercel may deliver an occurrence twice. If the lookup itself fails for a
  // passing reason, dispatch anyway: a duplicate run is harmless, a missed one is not.
  const existing = await findRun(github, occurrence);
  if (existing.run) return result("already_dispatched", 0, existing.status, existing.run);
  if (existing.status === 401 || existing.rateLimited) {
    return refused(0, existing.status, existing.rateLimited);
  }

  let status: number | null = null;
  let attempts = 0;
  for (let attempt = 1; attempt <= MAX_DISPATCHES; attempt += 1) {
    const reply = await github.call("/dispatches", DISPATCH_TIMEOUT_MS, {
      ref: REF,
      inputs: {
        execution_id: occurrence.executionId,
        scheduled_at: occurrence.scheduledAt.toISOString(),
        received_at: receivedAt.toISOString(),
      },
      return_run_details: true,
    });
    attempts = attempt;
    status = reply?.status ?? null;
    if (status !== null && status >= 200 && status < 300) {
      const created = runId((reply?.body as { workflow_run_id?: unknown } | null)?.workflow_run_id);
      if (created) return result("dispatched", attempt, status, created);
    } else if (status !== null && status < 500) {
      return refused(attempt, status, reply?.rateLimited ?? false);
    }
    const accepted = status !== null && status < 300;
    for (const delay of RECONCILE_DELAYS_MS) {
      await deps.sleep(delay);
      const { run } = await findRun(github, occurrence);
      if (run) return result("dispatched", attempt, status, run);
    }
    // Accepted without naming a run: a second request would only create a duplicate.
    if (accepted) break;
  }
  return result("unconfirmed", attempts, status);
}

export async function handleScheduledDispatch(
  headers: Headers,
  overrides: Partial<Dependencies> = {},
): Promise<Response> {
  const deps = { ...defaults, ...overrides };
  const reply = (status: number, body: Record<string, unknown>) =>
    Response.json(body, { status, headers: { "Cache-Control": "no-store" } });

  // Only Vercel's production deployment may start the production worker.
  if (deps.env.VERCEL_ENV !== "production") return reply(404, { error: "not_found" });
  const occurrence = parseOccurrence(headers);
  if (!occurrence) return reply(400, { error: "not_a_schedule_run" });

  const receivedAt = deps.now();
  const result = await dispatchWorker(
    occurrence,
    receivedAt,
    vercelIdentity(headers, deps.env),
    deps,
  );
  deps.log(
    JSON.stringify({
      event: "worker_trigger",
      origin: "vercel_schedule",
      outcome: result.outcome,
      execution_id: occurrence.executionId,
      scheduled_at: occurrence.scheduledAt.toISOString(),
      received_at: receivedAt.toISOString(),
      delay_seconds: Math.round((receivedAt.getTime() - occurrence.scheduledAt.getTime()) / 1000),
      attempts: result.attempts,
      github_status: result.githubStatus,
      connect_status: result.credential?.status ?? null,
      connect_error: result.credential?.code ?? null,
      github_run_id: result.runId,
      github_run_url: result.runId ? `${RUN_PAGE}/${result.runId}` : null,
    }),
  );
  return reply(STATUS[result.outcome], { outcome: result.outcome, run_id: result.runId });
}
